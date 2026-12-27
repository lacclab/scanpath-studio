"""The Streamlit-free progress hook (`scanpath_studio.shared.progress`)."""

from __future__ import annotations

import gc
import threading

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.dataio.synthetic import load_synthetic_data
from scanpath_studio.figures import plots
from scanpath_studio.shared import progress
from scanpath_studio.ui import tabs


def test_calls_without_an_active_task_do_nothing():
    progress.report(3, 10, unit="files")
    progress.step_to(1)
    assert progress.active() is None


def test_a_task_records_counts_and_moves_through_its_steps():
    with progress.task(("t", "steps"), title="Loading", steps=("Read", "Norm")) as task:
        progress.report(3, 10, unit="files")
        snap = task.snapshot()
        assert (snap.current, snap.done, snap.total, snap.unit) == (0, 3, 10, "files")
        progress.step_to(1, "Normalizing 5 rows")
        snap = task.snapshot()
        assert snap.current == 1
        assert snap.steps == ("Read", "Normalizing 5 rows")
        assert snap.done is None and snap.unit == ""
        assert snap.step_seconds[0] is not None and snap.step_seconds[1] is None


def test_a_report_marks_its_task_as_having_worked_but_a_step_does_not():
    """A gated card shows only once its task has done real work — a
    cache miss, which each build under one reports, if only with a bare
    ``report()``. Moving between steps is the orchestrator's bookkeeping, done
    on a cache hit just the same, so it counts for nothing."""
    with progress.task(("t", "worked"), title="Loading", steps=("a", "b")) as task:
        assert task.worked is False
        progress.step_to(1)
        assert task.worked is False
        progress.report()
        assert task.worked is True


def test_a_bare_report_marks_work_and_leaves_the_count_alone():
    """A bare ``report()`` says work is happening — and is a cancel checkpoint —
    but counts nothing: a run waiting on a build that another run is counting
    into the same, joined task must not wipe that build's live "1 of 3"."""
    with progress.task(("t", "bare"), title="Normalizing") as task:
        progress.report(1, 3, detail="fixations")
        progress.report()
        snap = task.snapshot()
    assert (snap.done, snap.total, snap.detail) == (1, 3, "fixations")
    assert task.worked is True


def test_step_to_never_moves_back():
    with progress.task(("t", "back"), title="x", steps=("a", "b", "c")) as task:
        progress.step_to(2)
        progress.step_to(1)
        assert task.snapshot().current == 2


def test_cancel_makes_the_next_checkpoint_raise():
    with progress.task(("t", "cancel"), title="x"):
        progress.cancel(("t", "cancel"))
        with pytest.raises(progress.Cancelled):
            progress.report(1, 2)
        with pytest.raises(progress.Cancelled):
            progress.step_to(1)


def test_cancelled_is_not_an_exception_so_broad_handlers_cannot_swallow_it():
    assert not issubclass(progress.Cancelled, Exception)
    assert issubclass(progress.Cancelled, BaseException)


def test_begin_joins_a_running_task_but_not_a_finished_or_cancelled_one():
    first = progress.begin(("t", "join"), title="x")
    assert progress.begin(("t", "join"), title="x") is first
    first.finish()
    second = progress.begin(("t", "join"), title="x")
    assert second is not first
    second.cancel()
    assert progress.begin(("t", "join"), title="x") is not second


def test_a_task_a_running_thread_holds_stays_joinable_and_goes_once_let_go():
    """A superseded run whose thread is still computing a load is what joining
    is for: while it holds its task, a new run's `begin` joins that task. Once
    nothing holds it, it leaves the registry, so the next `begin` starts afresh
    rather than keeping every session's tasks for the life of the server."""
    started, release = threading.Event(), threading.Event()

    def superseded_run():
        with progress.task(("t", "held"), title="Loading PoTeC"):
            started.set()
            release.wait(timeout=5)

    worker = threading.Thread(target=superseded_run, daemon=True)
    worker.start()
    try:
        assert started.wait(timeout=5)
        gc.collect()
        joined = progress.begin(("t", "held"), title="Loading again")
        title = joined.snapshot().title
        del joined  # hold nothing past this point
        assert title == "Loading PoTeC"  # the running task, joined
    finally:
        release.set()
        worker.join(timeout=5)
    gc.collect()
    assert ("t", "held") not in progress._REGISTRY
    fresh = progress.begin(("t", "held"), title="Loading again")
    assert fresh.snapshot().title == "Loading again"


def test_running_is_a_live_task_neither_finished_nor_cancelled():
    """A key a run left behind — one that ended by `st.stop()`, an exception or
    a rerun mid-load — is no load in flight once nothing holds its task."""
    held = progress.begin(("t", "running"), title="x")
    assert progress.running(("t", "running")) is True
    held.finish()
    assert progress.running(("t", "running")) is False

    cancelled = progress.begin(("t", "running-cancelled"), title="x")
    cancelled.cancel()
    assert progress.running(("t", "running-cancelled")) is False

    assert progress.running(("t", "running-never-begun")) is False

    dropped = progress.begin(("t", "running-dropped"), title="x")
    assert progress.running(("t", "running-dropped")) is True
    del dropped
    gc.collect()
    assert progress.running(("t", "running-dropped")) is False


def test_begin_fresh_replaces_any_existing_record_even_mid_flight():
    first = progress.begin(("t", "fresh"), title="x")
    second = progress.begin(("t", "fresh"), title="x", fresh=True)
    assert second is not first
    assert not first.finished and not first.cancelled  # replaced, not touched
    assert progress.begin(("t", "fresh"), title="x") is second


def test_finish_records_the_duration_under_its_duration_key():
    task = progress.begin(("t", "dur"), title="x")
    seconds = task.finish(duration_key=("dataset", "Demo"))
    assert progress.last_duration(("dataset", "Demo")) == pytest.approx(seconds)
    assert task.snapshot().finished


def test_the_active_task_belongs_to_its_own_thread():
    seen = []
    with progress.task(("t", "thread"), title="x"):
        worker = threading.Thread(target=lambda: seen.append(progress.active()))
        worker.start()
        worker.join()
    assert seen == [None]


def test_snapshots_stay_consistent_while_another_thread_reports():
    task = progress.begin(("t", "race"), title="x")
    stop = threading.Event()

    def writer():
        i = 0
        while not stop.is_set():
            i += 1
            task.report(i, i + 5)

    worker = threading.Thread(target=writer)
    worker.start()
    try:
        for _ in range(2000):
            snap = task.snapshot()
            assert snap.done is None or snap.done <= snap.total
    finally:
        stop.set()
        worker.join()


def test_scope_clears_a_task_left_active_by_an_earlier_run():
    token = progress.activate(progress.begin(("t", "stale"), title="x"))
    try:
        with progress.scope():
            assert progress.active() is None
    finally:
        progress.deactivate(token)


class _FakeTime:
    """A clock the test moves by hand, and a sleep that only records."""

    def __init__(self):
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


@pytest.fixture
def fake_time(monkeypatch):
    fake = _FakeTime()
    monkeypatch.setattr(progress, "_clock", fake.clock)
    monkeypatch.setattr(progress, "_sleep", fake.sleep)
    return fake


def test_reporting_hands_the_gil_over_at_most_every_yield_interval(fake_time):
    """A CPU-bound build on the script thread starves the server's event loop,
    so nothing a run sends reaches the browser until the build ends — a card's
    own reveal included. A report inside a task therefore sleeps briefly, but
    only once per ``YIELD_EVERY_S``, counted from the task's start."""
    step = progress.YIELD_EVERY_S
    with progress.task(("t", "yield"), title="Building"):
        progress.report(0, 10)  # the task has only just begun
        fake_time.now += step * 0.4
        progress.report(1, 10)  # too soon
        fake_time.now += step * 0.4
        progress.report(2, 10)  # still too soon (0.8 of the interval)
        fake_time.now += step * 0.4
        progress.report(3, 10)  # 1.2 intervals since the task began: yields
        fake_time.now += step * 3
        progress.step_to(1)  # a step change is a checkpoint too
    assert fake_time.sleeps == [progress.YIELD_S] * 2


def test_a_quick_task_never_sleeps(fake_time):
    """The first yield comes one interval into a task, not at its first
    checkpoint: the page card's step change is one on every plain rerun, and a
    quick run must not pay a sleep for it."""
    with progress.task(("t", "quick"), title="Loading", steps=("a", "b")):
        progress.step_to(1)
        fake_time.now += progress.YIELD_EVERY_S * 0.9
        progress.report(1, 2)
    assert fake_time.sleeps == []


def test_no_yield_without_an_active_task(fake_time):
    progress.report(1, 2)
    progress.step_to(1)
    assert fake_time.sleeps == []


def test_a_cancelled_task_raises_before_it_yields(fake_time):
    with progress.task(("t", "yield-cancel"), title="Building") as task:
        task.cancel()
        with pytest.raises(progress.Cancelled):
            progress.report(0, 10)
    assert fake_time.sleeps == []


def test_building_a_replay_reports_every_frame():
    words, fixations = api.load_scanpath_data(*load_synthetic_data(), names="canonical")
    pid = str(fixations["participant_id"].iloc[0])
    trial = str(fixations["trial_id"].iloc[0])
    with progress.task(("t", "replay"), title="x", steps=("Building frames",)) as task:
        fig = api.animate_scanpath(words, fixations, pid, trial)
    snap = task.snapshot()
    assert snap.unit == "frames"
    assert snap.done == snap.total == len(fig.frames)


@pytest.mark.parametrize("repeats", [1, 100])
def test_a_replay_cancelled_mid_build_caches_nothing_and_the_next_starts_afresh(
    monkeypatch,
    repeats,
):
    """A cancelled replay stops within a frame — `Cancelled` straight
    out of the app's cached build — and, having returned nothing, leaves
    nothing in the cache. The next build, under a fresh task (`begin` never
    joins a cancelled one), is a miss: it starts again from the first frame
    and runs to the last."""
    words, fixations = api.load_scanpath_data(*load_synthetic_data(), names="canonical")
    if repeats > 1:
        fixations = pd.concat(
            [
                fixations.assign(timestamp_ms=fixations.timestamp_ms + offset * 1000)
                for offset in range(repeats)
            ],
            ignore_index=True,
        )
        fixations["order_in_trial"] = range(1, len(fixations) + 1)
    pid = str(fixations["participant_id"].iloc[0])
    trial = str(fixations["trial_id"].iloc[0])
    plan = tabs._plan_replay(
        words,
        fixations,
        None,
        None,
        selected_participant=pid,
        selected_trial=trial,
        compare_participant=None,
        compare_trial=None,
        settings=plots.FigureSettings.from_mapping(
            {},
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
        ),
        viz_settings={"critical_span_style": "None"},
        playback_speed=1.0,
    )
    key = ("t", "replay-cancelled-mid-build")
    frames: list[int] = []
    builds: list[int] = []
    real_report, real_build = progress.report, tabs.build_scanpath_replay

    def report(done=None, total=None, **kwargs):
        if kwargs.get("unit") == "stages":
            frames.append(done)
            if done == 3 and len(builds) == 1:  # a few frames into the first build
                progress.cancel(key)
        real_report(done, total, **kwargs)

    def build(*args, **kwargs):
        builds.append(len(builds) + 1)
        return real_build(*args, **kwargs)

    def replay():
        return tabs._cached_scanpath_animation(
            words, fixations, plan.frame_settings, None, None, anim_key=plan.key
        )

    monkeypatch.setattr(progress, "report", report)
    monkeypatch.setattr(tabs, "build_scanpath_replay", build)
    tabs._cached_scanpath_animation.clear()
    try:
        with progress.task(key, title="Building the animation") as cancelled:
            with pytest.raises(progress.Cancelled):
                replay()
        assert cancelled.cancelled
        assert frames == [0, 1, 2, 3]
        frames.clear()
        with progress.task(key, title="Building the animation") as fresh:
            fig, _frame_step_ms = replay()
        assert fresh is not cancelled and not fresh.cancelled
        assert builds == [1, 2]  # a miss: the cancelled build cached nothing
        assert len(fig.layout.meta["scanpath_frame_times_ms"]) > 3
        assert frames == [0, 1, 2, 3, 4]
        snap = fresh.snapshot()
        assert snap.done == snap.total == 4
    finally:
        tabs._cached_scanpath_animation.clear()


def test_two_threads_reporting_to_one_task_share_one_yield(monkeypatch):
    """A joined task is reported to from two threads. The slot is claimed under
    the task's lock *before* the sleep, so while one thread sleeps the other
    sees the window taken — one yield per window, not one per thread."""
    sleeps: list[float] = []
    in_sleep = threading.Event()
    release = threading.Event()

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 1:  # hold the first sleeper mid-yield
            in_sleep.set()
            release.wait(timeout=5)

    now = [100.0]
    monkeypatch.setattr(progress, "_clock", lambda: now[0])
    monkeypatch.setattr(progress, "_sleep", sleep)
    task = progress.Task(("t", "joined"), title="Building")
    now[0] += progress.YIELD_EVERY_S  # past the task's first interval, then held
    first = threading.Thread(target=task.report, args=(0, 10), daemon=True)
    first.start()
    try:
        assert in_sleep.wait(timeout=5)
        task.report(1, 10)  # the second thread, mid-way through the first's yield
    finally:
        release.set()
        first.join(timeout=5)
    assert not first.is_alive()
    assert sleeps == [progress.YIELD_S]
