"""The no-copy frame cache.

``st.cache_data`` hands every caller a private deep copy of its result. For the
corpus-scale frames that costs ~1.15 s and ~1.2 GB of churn on every rerun — on
data the app already has, and never writes to (see
``tests/test_frame_immutability.py``). ``frame_cache`` keeps the last result per
slot and hands back *the object itself*.

`_shared_build` lets a rerun join a build already in flight instead of starting
a second. "Latest request wins": a build that finishes only publishes into the
shared cache while its key is still the slot's most recently *requested* one,
so a superseded build's late finish can never clobber a newer result. The owner
branch is exception-safe end to end — a raising `lookup`/`publish` must never
leak the in-flight registry entry or hang a waiter forever.
"""

from __future__ import annotations

import ast
import contextlib
import logging
import threading
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import pytest
import streamlit as st

from scanpath_studio.dataio import data as data_module
from scanpath_studio.dataio.data import _shared_build, frame_cache
from scanpath_studio.shared import progress
from tests import made_up_study
from tests.package_modules import MODULE_FILES

#: Every threaded test below is fully deterministic (Event-based, no sleeps)
#: and should finish in well under a second; this is a backstop only — a
#: regression that reintroduces a hang fails the test instead of the whole
#: suite.
_THREAD_TEST_TIMEOUT = 30


def _frame(n=3):
    return pd.DataFrame({"a": range(n)})


def _must_not_run():
    raise AssertionError("must not build — a waiter should not rebuild here")


class _FlagWaitEvent(threading.Event):
    """A `threading.Event` that flags when a caller is actually blocked in
    `wait()` — deterministic tests need to know a waiter has genuinely reached
    `entry.done.wait()` before releasing the owner, rather than guessing with
    a sleep."""

    def __init__(self):
        super().__init__()
        self.waiting = threading.Event()

    def wait(self, timeout=None):
        self.waiting.set()
        return super().wait(timeout)


@dataclass
class _FlagWaitInFlight:
    """A drop-in `data._InFlight` whose `done` is a `_FlagWaitEvent`."""

    done: _FlagWaitEvent = field(default_factory=_FlagWaitEvent)
    value: object = None
    ok: bool = False
    error: Exception | None = None


def _run_daemon(target) -> threading.Thread:
    """Start `target` as a **daemon** thread: a regression that leaves it parked
    forever must not also block pytest — or the whole process — from exiting. Every
    caller still joins it with a bounded timeout and asserts it actually finished;
    the daemon flag is the second line of defense, not the only one."""
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread


def _join_or_fail(thread: threading.Thread, *, timeout: float = 5) -> None:
    thread.join(timeout=timeout)
    assert not thread.is_alive(), "thread did not finish within the timeout"


def _wait_or_fail(event: threading.Event, *, timeout: float = 5, msg: str) -> None:
    assert event.wait(timeout=timeout), msg


@contextlib.contextmanager
def _released_afterward(release: threading.Event):
    """`release.set()` always runs on the way out: an owner thread parked on
    `release.wait()` must never be left hanging just because an assertion
    inside the block failed first."""
    try:
        yield
    finally:
        release.set()


class TestFrameCache:
    def test_a_repeat_call_returns_the_very_same_object(self):
        built = _frame()
        first = frame_cache("t_same", "k", lambda: built)
        second = frame_cache("t_same", "k", lambda: _frame(99))
        assert first is second is built

    def test_it_does_not_rebuild_when_the_key_is_unchanged(self):
        calls = []

        def build():
            calls.append(1)
            return _frame()

        frame_cache("t_build", "k", build)
        frame_cache("t_build", "k", build)
        assert len(calls) == 1

    def test_a_new_key_rebuilds(self):
        first = frame_cache("t_key", "k1", _frame)
        second = frame_cache("t_key", "k2", _frame)
        assert first is not second

    def test_it_keeps_only_the_latest_entry(self):
        """Holding the previous corpus beside the current one would cost more
        memory than the copy it replaces."""
        first = frame_cache("t_evict", "k1", _frame)
        frame_cache("t_evict", "k2", _frame)
        assert frame_cache("t_evict", "k1", _frame) is not first

    def test_keep_two_serves_the_previous_entry_back(self):
        """Switching A → B → A must not rebuild A."""
        a = frame_cache("t_keep", "A", _frame, keep=2)
        b = frame_cache("t_keep", "B", _frame, keep=2)
        assert frame_cache("t_keep", "A", _must_not_run, keep=2) is a
        assert frame_cache("t_keep", "B", _must_not_run, keep=2) is b

    def test_keep_two_still_evicts_the_third(self):
        a = frame_cache("t_keep3", "A", _frame, keep=2)
        frame_cache("t_keep3", "B", _frame, keep=2)
        frame_cache("t_keep3", "C", _frame, keep=2)
        assert frame_cache("t_keep3", "A", _frame, keep=2) is not a

    def test_keep_two_evicts_the_least_recently_used(self):
        a = frame_cache("t_keep_lru", "A", _frame, keep=2)
        frame_cache("t_keep_lru", "B", _frame, keep=2)
        frame_cache("t_keep_lru", "A", _must_not_run, keep=2)  # A is current
        frame_cache("t_keep_lru", "C", _frame, keep=2)  # B goes, not A
        assert frame_cache("t_keep_lru", "A", _must_not_run, keep=2) is a

    def test_slots_are_independent(self):
        a = frame_cache("t_a", "k", _frame)
        frame_cache("t_b", "k", _frame)
        assert frame_cache("t_a", "k", _frame) is a

    def test_it_still_works_with_no_session_state(self, monkeypatch):
        """The API and CLI import this module outside a Streamlit runtime."""
        import scanpath_studio.dataio.data as data_module

        def _no_state():
            raise RuntimeError("no runtime")

        monkeypatch.setattr(data_module.lazy_streamlit, "session_state", _no_state)
        built = _frame()
        assert frame_cache("t_bare", "k", lambda: built) is built


class TestFilterToKeysCached:
    """A narrowing step reads both tables in full, so it is worked out once per
    change of the frames or of the readings it keeps, and its slot is emptied
    once there is nothing to narrow."""

    @staticmethod
    def _pool() -> tuple[pd.DataFrame, pd.DataFrame]:
        words = pd.DataFrame(
            {"participant_id": ["p", "p", "q"], "trial_id": ["1", "2", "1"]}
        )
        return words, words.assign(x=1.0)

    def test_the_same_readings_give_the_same_frames_back(self):
        from scanpath_studio.dataio.data import filter_to_keys_cached

        words, fixations = self._pool()
        first = filter_to_keys_cached(words, fixations, {("p", "1")}, slot="t_keys")
        again = filter_to_keys_cached(words, fixations, [("p", "1")], slot="t_keys")
        assert again[0] is first[0] and again[1] is first[1]
        assert first[1][["participant_id", "trial_id"]].values.tolist() == [["p", "1"]]
        other = filter_to_keys_cached(words, fixations, {("q", "1")}, slot="t_keys")
        assert other[1]["participant_id"].tolist() == ["q"]

    def test_no_readings_to_keep_hands_the_pool_back_and_empties_the_slot(self):
        from scanpath_studio.dataio.data import filter_to_keys_cached

        words, fixations = self._pool()
        filter_to_keys_cached(words, fixations, {("p", "1")}, slot="t_keys_off")
        assert "t_keys_off" in st.session_state[data_module._FRAME_CACHE_KEY]
        back = filter_to_keys_cached(words, fixations, None, slot="t_keys_off")
        assert back[0] is words and back[1] is fixations
        assert "t_keys_off" not in st.session_state[data_module._FRAME_CACHE_KEY]


class TestClearFrameCache:
    """`clear_computation_cache` must reach it, or a deleted dataset's frames
    outlive the delete — the thing that function exists to prevent."""

    def test_clearing_drops_every_slot(self):
        from scanpath_studio.dataio.data import clear_frame_cache

        first = frame_cache("t_clear_a", "k", _frame)
        frame_cache("t_clear_b", "k", _frame)
        clear_frame_cache()
        assert frame_cache("t_clear_a", "k", _frame) is not first

    def test_clearing_is_safe_with_no_session_state(self, monkeypatch):
        import scanpath_studio.dataio.data as data_module
        from scanpath_studio.dataio.data import clear_frame_cache

        def _no_state():
            raise RuntimeError("no runtime")

        monkeypatch.setattr(data_module.lazy_streamlit, "session_state", _no_state)
        clear_frame_cache()  # must not raise


class TestFingerprintsOutliveTheRun:
    """A frame `frame_cache` hands back as the same object run after run is
    named by its slot and key, which decide its content — it is never hashed at
    all. Re-hashing the normalized pair on every rerun would cost ~0.5 s of a
    1.9 s rerun at 50× the demo."""

    def _counting(self, monkeypatch):
        from scanpath_studio.dataio import data

        calls = []
        real = data._compute_frame_fingerprint
        monkeypatch.setattr(
            data,
            "_compute_frame_fingerprint",
            lambda df: calls.append(1) or real(df),
        )
        return data, calls

    def test_a_cached_frame_is_named_by_its_key_not_hashed(self, monkeypatch):
        data, calls = self._counting(monkeypatch)
        pair = frame_cache("t_fp_stable", "k", lambda: (_frame(5), _frame(7)))
        seen = set()
        for _ in range(3):
            seen.add(tuple(data.frame_fingerprint(f) for f in pair))
        assert calls == []
        assert seen == {
            (
                data.Assigned(("frame_cache", "t_fp_stable", "k", 0)),
                data.Assigned(("frame_cache", "t_fp_stable", "k", 1)),
            )
        }

    def test_an_input_handed_back_keeps_its_own_fingerprint(self, monkeypatch):
        """A build with nothing to do returns its input; one object, one ID."""
        data, _ = self._counting(monkeypatch)
        source = _frame(5)
        data.assign_fingerprint(source, "the source")
        out = frame_cache("t_fp_passthrough", "k", lambda: source)
        assert out is source
        assert data.frame_fingerprint(out) == data.Assigned("the source")

    def test_a_vouched_frame_is_hashed_once(self, monkeypatch):
        data, calls = self._counting(monkeypatch)
        frame = _frame(5)
        data.vouch_for_frames((frame,))
        seen = set()
        for _ in range(3):
            seen.add(data.frame_fingerprint(frame))
        assert len(calls) == 1
        assert seen == {data._compute_frame_fingerprint(frame)}

    def test_any_other_frame_is_hashed_on_every_call(self, monkeypatch):
        data, calls = self._counting(monkeypatch)
        frame = _frame(5)
        for _ in range(3):
            data.frame_fingerprint(frame)
        assert len(calls) == 3


class TestSourceLabels:
    """A cached loader's frames are named by the load they came from.

    `st.cache_data` hands out a fresh copy per call, so the label rides in
    `attrs` (which survive the copy) and `adopt_source` moves it onto the object.
    """

    @staticmethod
    def _cache_copy(value):
        import pickle

        return pickle.loads(pickle.dumps(value))

    def _load(self):
        return data_module.stamp_source((_frame(4), _frame(6)))

    def test_every_copy_of_one_load_gets_the_same_fingerprint(self):
        stored = self._load()
        first, second = self._cache_copy(stored), self._cache_copy(stored)
        data_module.adopt_source(*first)
        data_module.adopt_source(*second)
        fp = data_module.frame_fingerprint
        assert [fp(f) for f in first] == [fp(f) for f in second]
        assert fp(first[0]) != fp(first[1])
        assert isinstance(fp(first[0]), data_module.Assigned)

    def test_another_load_of_the_same_content_is_a_new_source(self):
        """A re-upload must not match the old file — even when its content happens
        to be identical, which only costs a recompute."""
        a, b = self._cache_copy(self._load()), self._cache_copy(self._load())
        data_module.adopt_source(*a)
        data_module.adopt_source(*b)
        fp = data_module.frame_fingerprint
        assert fp(a[0]) != fp(b[0])

    def test_the_label_comes_off_so_nothing_derived_inherits_it(self):
        frames = self._cache_copy(self._load())
        data_module.adopt_source(*frames)
        assert data_module.SOURCE_TOKEN_ATTR not in frames[0].attrs
        derived = frames[0][frames[0]["a"] > 1]
        assert data_module.SOURCE_TOKEN_ATTR not in derived.attrs
        assert isinstance(data_module.frame_fingerprint(derived), data_module.Hashed)

    def test_an_unlabelled_frame_is_left_to_the_hash(self):
        frame = _frame(4)
        data_module.adopt_source(frame, None)
        assert isinstance(data_module.frame_fingerprint(frame), data_module.Hashed)


class TestDerivedFingerprints:
    """A filtered pool is named by its inputs and its settings."""

    def _parents(self):
        words, fixations = _frame(4), _frame(6)
        data_module.assign_fingerprint(words, "words")
        data_module.assign_fingerprint(fixations, "fixations")
        return words, fixations

    def _derive(self, parents, params):
        out = tuple(frame.iloc[1:] for frame in parents)
        data_module.assign_derived(out, "filter", parents, params)
        return tuple(data_module.frame_fingerprint(frame) for frame in out)

    def test_the_same_step_names_its_output_the_same_way(self):
        parents = self._parents()
        params = {"participants": ["p2", "p1"], "metadata": {"group": {"a"}}}
        assert self._derive(parents, params) == self._derive(parents, params)

    def test_other_settings_or_other_inputs_are_another_output(self):
        parents = self._parents()
        first = self._derive(parents, ["p1"])
        assert self._derive(parents, ["p2"]) != first
        others = (_frame(4), _frame(6))
        data_module.assign_fingerprint(others[0], "corrected words")
        data_module.assign_fingerprint(others[1], "fixations")
        assert self._derive(others, ["p1"]) != first

    def test_a_step_with_nothing_to_do_keeps_the_parent(self):
        words, fixations = self._parents()
        data_module.assign_derived((words, fixations), "filter", (words, fixations))
        assert data_module.frame_fingerprint(words) == data_module.Assigned("words")

    def test_unhashable_settings_fall_back_to_the_hash(self):
        parents = self._parents()
        out = tuple(frame.iloc[1:] for frame in parents)
        data_module.assign_derived(out, "filter", parents, {"x": pd.Series([1])})
        assert isinstance(data_module.frame_fingerprint(out[0]), data_module.Hashed)


def _assert_named(entry: dict) -> None:
    """Every table of the dataset ``entry`` is in the fingerprint registry,
    named or vouched for, so no run hashes it more than once in its life."""
    for table in ("words", "fixations", "raw_gaze"):
        frame = entry.get(table)
        if isinstance(frame, pd.DataFrame) and not frame.empty:
            assert data_module.registered(frame), table


class TestEveryWayIntoTheStoreNamesItsTables:
    """However a dataset's tables reach `_datasets`, they arrive named or
    vouched for, so a session holding the dataset hashes each at most once."""

    def test_adding_a_dataset(self, monkeypatch):
        from tests.conftest import answer_setup_step
        from tests.test_apptest import TestSetupWizard, _make_apptest

        app = TestSetupWizard._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, at.exception
        _assert_named(
            at.session_state["_datasets"][at.session_state["data_source_choice"]]
        )

    def test_saving_a_drawing(self, monkeypatch):
        from scanpath_studio.figures.authoring import (
            authoring_json,
            layout_text,
            sample_draft,
        )
        from scanpath_studio.ui import app, wizard
        from tests.test_dataset_lifecycle import _FakeSt

        session: dict = {"data_source_choice": app.AUTHOR_CHOICE}
        monkeypatch.setattr(app, "st", _FakeSt(session))
        monkeypatch.setattr(wizard, "st", _FakeSt(session))
        text, layout, events = sample_draft()
        app._save_authored_dataset(
            "Pilot",
            {
                "words": layout_text(text, **layout),
                "fixations": pd.DataFrame({"duration_ms": [200]}),
                "authoring": authoring_json(text, events, layout=layout),
                "setup": {"canvas_width": 800, "canvas_height": 400},
            },
        )
        _assert_named(session["_datasets"][session["_pending_source_choice"]])

    def test_saving_a_new_mapping(self):
        from tests.test_remap import TestStimulusLevelWordsRemap as Remap

        entry, pending = Remap()._entry_and_pending(*Remap()._stored())
        pending["fixations"] = {**pending["fixations"], "x": "y"}
        problems, saved = Remap._apply(entry, pending)
        assert not problems and saved["fixations"] is not entry["fixations"]
        _assert_named(saved)

    def test_saving_a_mapping_again_makes_tables_known_by_their_content(self):
        """A dataset stored without its upload is re-derived on every Save; a
        Save that makes a table it made before gives it the same fingerprint,
        so every cache the first Save's table filled serves the second's."""
        from tests.test_remap import TestStimulusLevelWordsRemap as Remap

        entry, pending = Remap()._entry_and_pending(*Remap()._stored())
        pending["fixations"] = {**pending["fixations"], "x": "y"}
        saved = [Remap._apply(entry, dict(pending))[1] for _ in range(2)]
        assert saved[0]["fixations"] is not saved[1]["fixations"]
        fingerprint = data_module.frame_fingerprint
        assert fingerprint(saved[0]["fixations"]) == fingerprint(saved[1]["fixations"])

    def test_saving_a_mapping_read_from_the_kept_files(self):
        from tests.test_remap import TestEditingADatasetThatKeptItsUpload as Kept

        raw_w, raw_f = Kept._raw()
        entry = Kept()._entry(words=raw_w, fixations=raw_f)
        fixations = {**Kept._FIXATIONS, "duration": "dur_alt"}
        problems, saved = Kept._apply(entry, {"fixations": fixations})
        assert not problems and saved["fixations"] is not entry["fixations"]
        _assert_named(saved)

    def test_saving_with_a_table_added(self):
        from tests.test_remap import TestEditingADatasetThatKeptItsUpload as Kept

        raw_w, raw_f = Kept._raw()
        problems, saved = Kept._apply(
            Kept()._entry(words=raw_w),
            {"words": Kept._WORDS, "fixations": Kept._FIXATIONS},
            added=["fixations"],
            raws={"fixations": raw_f},
        )
        assert not problems and not saved["fixations"].empty
        _assert_named(saved)

    def test_restoring_a_dataset(self, tmp_path):
        from scanpath_studio.dataio import persistence
        from tests.test_persistence import _dataset

        assert persistence.save_state({"_datasets": {"study": _dataset()}}, tmp_path)
        session: dict = {}
        assert persistence.restore_state(session, tmp_path)
        _assert_named(session["_datasets"]["study"])

    def test_retrying_a_held_back_dataset(self, tmp_path):
        from scanpath_studio.dataio import persistence
        from tests.test_persistence import _dataset, _frame_files

        assert persistence.save_state({"_datasets": {"study": _dataset()}}, tmp_path)
        path = _frame_files(tmp_path, "study")["fixations"]
        backup = path.read_bytes()
        path.unlink()
        session: dict = {}
        persistence.restore_state(session, tmp_path)
        assert "study" not in session.get("_datasets", {})
        path.write_bytes(backup)
        assert persistence.retry_failed_datasets(session, tmp_path) == {}
        _assert_named(session["_datasets"]["study"])

    def test_adding_tables_no_cache_slot_named(self):
        """A conversion superseded before it published reaches ✅ Add dataset
        with tables no cache slot names; the add names them."""
        from scanpath_studio.ui import wizard
        from tests.test_persistence import _dataset

        tables = _dataset()
        assert not any(data_module._known(tables[k]) for k in ("words", "fixations"))
        wizard.enter_add_data_wizard()
        st.session_state["_wizard_finalize_payload"] = {
            "words": tables["words"],
            "fixations": tables["fixations"],
            "raw_gaze": pd.DataFrame(),
        }
        st.session_state["wizard_dataset_name"] = "Fresh"
        wizard._finalize_wizard_dataset()
        token = st.session_state["_pending_source_choice"]
        _assert_named(st.session_state["_datasets"][token])

    def test_every_write_into_the_store_is_one_of_these(self):
        """Nothing names the store's tables on a run, so each function that
        puts a dataset into `_datasets` is listed here with the test above
        that shows it arrives named. A new one fails this until it names its
        tables (`data.assign_new`, a `frame_cache` slot, a restore) and gets a
        test of its own."""
        writers = {
            "app._save_authored_dataset": "test_saving_a_drawing",
            "persistence._restore_manifest": "test_restoring_a_dataset",
            "persistence.retry_failed_datasets": "test_retrying_a_held_back_dataset",
            "dataset_editor._apply_remap": "test_saving_a_new_mapping",
            # Drops the kept copy's record; the tables are the ones it held.
            "dataset_editor._drop_unreadable_copy": "test_saving_a_mapping_read_from_the_kept_files",
            "wizard._finalize_wizard_dataset": "test_adding_tables_no_cache_slot_named",
        }
        assert _store_writers() == set(writers)
        assert all(hasattr(self, test) for test in writers.values())


_STORE_KEY = "_datasets"


def _names_store(node: ast.AST) -> bool:
    return any(
        isinstance(n, ast.Constant) and n.value == _STORE_KEY for n in ast.walk(node)
    )


def _store_aliases(func: ast.AST) -> set[str]:
    """Local names ``func`` binds to the store (``store = …["_datasets"]``)."""
    return {
        target.id
        for n in ast.walk(func)
        if isinstance(n, ast.Assign)
        and isinstance(n.value, ast.Subscript | ast.Call)
        and _names_store(n.value)
        for target in n.targets
        if isinstance(target, ast.Name)
    }


def _is_store(expr: ast.AST, aliases: set[str]) -> bool:
    return (isinstance(expr, ast.Name) and expr.id in aliases) or (
        isinstance(expr, ast.Subscript) and _names_store(expr.slice)
    )


def _writes_store(func: ast.AST) -> bool:
    """Whether ``func`` assigns ``…["_datasets"]``, an entry of it or of a name
    bound to it, or calls ``update`` / ``setdefault`` on it."""
    aliases = _store_aliases(func)
    for n in ast.walk(func):
        if isinstance(n, ast.Assign | ast.AugAssign):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            if any(
                isinstance(t, ast.Subscript)
                and (
                    (isinstance(t.slice, ast.Constant) and t.slice.value == _STORE_KEY)
                    or _is_store(t.value, aliases)
                )
                for t in targets
            ):
                return True
        elif (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr in {"update", "setdefault"}
            and _is_store(n.func.value, aliases)
        ):
            return True
    return False


def _store_writers() -> set[str]:
    """Each package function that writes into `_datasets` (`_writes_store`),
    as ``module.qualname``."""
    found: set[str] = set()

    def visit(node: ast.AST, module: str, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                if not isinstance(child, ast.ClassDef) and _writes_store(child):
                    found.add(f"{module}.{prefix}{child.name}")
                visit(child, module, f"{prefix}{child.name}.")

    for module, path in MODULE_FILES.items():
        visit(ast.parse(path.read_text(encoding="utf-8")), module, "")
    return found


@pytest.mark.timeout(_THREAD_TEST_TIMEOUT)
class TestSharedBuild:
    """A rerun joins a build already in flight instead of starting one.

    Deterministic throughout: every test
    monkeypatches `data._InFlight` so the owner's build blocks on a `release`
    Event, and waits for `entry.done.waiting` — set only once a second caller
    has genuinely reached `entry.done.wait()` — before releasing it. A
    `_shared_build` that shares nothing fails these tests loudly: the
    `data_module._INFLIGHT[ident]` lookup right after `registered.wait()`
    raises `KeyError`, since a non-sharing implementation never registers
    anything there. Every wait/join is bounded and asserted, `release` always
    fires (even if an earlier assertion in the block failed), and threads are
    daemons — a regression that reintroduces a hang fails fast instead of
    parking the test suite.
    """

    def test_two_callers_share_one_build(self, monkeypatch):
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        registered = threading.Event()
        release = threading.Event()
        calls = []

        def build():
            calls.append(1)
            registered.set()
            release.wait()
            return object()

        results = {}
        owner = _run_daemon(
            lambda: results.__setitem__("owner", _shared_build(("s", 1), build))
        )
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")
            entry = data_module._INFLIGHT[("s", 1)]

            waiter = _run_daemon(
                lambda: results.__setitem__(
                    "waiter", _shared_build(("s", 1), _must_not_run)
                )
            )
            _wait_or_fail(entry.done.waiting, msg="waiter never reached done.wait()")
        _join_or_fail(owner)
        _join_or_fail(waiter)

        assert len(calls) == 1
        assert results["owner"] is results["waiter"]

    def test_a_cancelled_owner_leaves_the_waiter_to_build_it_itself(self, monkeypatch):
        """A `BaseException` that is *not* an `Exception` (`progress.Cancelled`,
        Streamlit's `StopException`) means nobody actually finished the build:
        a waiter must build it itself. Contrast with the ordinary-exception
        test below, where it must not."""
        from scanpath_studio.shared import progress

        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        registered = threading.Event()
        release = threading.Event()
        calls = []

        def cancelled():
            calls.append("owner")
            registered.set()
            release.wait()
            raise progress.Cancelled("stop")

        def succeeding():
            calls.append("waiter")
            return "ok"

        errors = []
        results = {}

        def owner_call():
            try:
                _shared_build(("s", 2), cancelled)
            except progress.Cancelled as exc:
                errors.append(exc)

        owner = _run_daemon(owner_call)
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")
            entry = data_module._INFLIGHT[("s", 2)]

            waiter = _run_daemon(
                lambda: results.__setitem__(
                    "waiter", _shared_build(("s", 2), succeeding)
                )
            )
            _wait_or_fail(entry.done.waiting, msg="waiter never reached done.wait()")
        _join_or_fail(owner)
        _join_or_fail(waiter)

        assert calls == ["owner", "waiter"]
        assert errors
        assert results["waiter"] == "ok"

    def test_an_ordinary_error_is_re_raised_in_the_waiter_not_rebuilt(
        self, monkeypatch
    ):
        """An ordinary `Exception` is not a cancellation — re-running the owner's
        build would just fail again the same way, so every waiter gets the SAME
        exception instead of rebuilding."""
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        registered = threading.Event()
        release = threading.Event()
        calls = []
        boom = RuntimeError("boom")

        def failing():
            calls.append("owner")
            registered.set()
            release.wait()
            raise boom

        def must_not_run():
            calls.append("waiter")
            raise AssertionError("the waiter must not rebuild")

        owner_errors = []
        waiter_errors = []

        def owner_call():
            try:
                _shared_build(("s", 3), failing)
            except RuntimeError as exc:
                owner_errors.append(exc)

        def waiter_call():
            try:
                _shared_build(("s", 3), must_not_run)
            except RuntimeError as exc:
                waiter_errors.append(exc)

        owner = _run_daemon(owner_call)
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")
            entry = data_module._INFLIGHT[("s", 3)]

            waiter = _run_daemon(waiter_call)
            _wait_or_fail(entry.done.waiting, msg="waiter never reached done.wait()")
        _join_or_fail(owner)
        _join_or_fail(waiter)

        assert calls == ["owner"]
        assert owner_errors == [boom]
        assert waiter_errors == [boom]

    def test_a_waiter_gets_its_own_publish_opportunity(self, monkeypatch):
        """The owner's own `publish` decides against whatever key was latest *at its
        own decision time* — a joined waiter's request can itself be the latest
        again by the time it wakes, so it gets an independent, guarded shot at
        publishing too. Proven here by giving the owner and the waiter two DIFFERENT
        publish callbacks and asserting both actually ran with the shared value."""
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        ident = ("s", "waiter-publish")
        registered = threading.Event()
        release = threading.Event()
        owner_publish_calls = []
        waiter_publish_calls = []

        def build():
            registered.set()
            release.wait()
            return "value"

        results = {}

        def owner_call():
            results["owner"] = _shared_build(
                ident, build, publish=owner_publish_calls.append
            )

        def waiter_call():
            results["waiter"] = _shared_build(
                ident, _must_not_run, publish=waiter_publish_calls.append
            )

        owner = _run_daemon(owner_call)
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")
            entry = data_module._INFLIGHT[ident]

            waiter = _run_daemon(waiter_call)
            _wait_or_fail(entry.done.waiting, msg="waiter never reached done.wait()")
        _join_or_fail(owner)
        _join_or_fail(waiter)

        assert results["owner"] == results["waiter"] == "value"
        assert owner_publish_calls == ["value"]
        assert waiter_publish_calls == ["value"]

    def test_a_raising_publish_does_not_leak_the_entry_or_hang_a_waiter(
        self, monkeypatch, caplog
    ):
        """The entry is always popped and `done` always signalled, even when
        `publish` raises (as `_vouch_for_frames` can, racing another session's
        concurrent insert) — otherwise the `_INFLIGHT` entry leaks and every
        waiter, already joined or not, hangs forever. Both failures are
        WARNINGs: swallowed, a publish that keeps failing would show only as
        every rerun rebuilding."""
        caplog.set_level(logging.DEBUG, logger=data_module.__name__)
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        ident = ("s", "raising-publish")
        registered = threading.Event()
        release = threading.Event()

        def raising_publish(value):
            raise RuntimeError("dictionary changed size during iteration")

        def build():
            registered.set()
            release.wait()
            return "value"

        results = {}

        def owner_call():
            results["owner"] = _shared_build(ident, build, publish=raising_publish)

        def waiter_call():
            results["waiter"] = _shared_build(
                ident, _must_not_run, publish=raising_publish
            )

        owner = _run_daemon(owner_call)
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")
            entry = data_module._INFLIGHT[ident]

            waiter = _run_daemon(waiter_call)
            _wait_or_fail(entry.done.waiting, msg="waiter never reached done.wait()")
        _join_or_fail(owner)
        _join_or_fail(waiter)  # must not hang despite `publish` always raising

        assert results["owner"] == "value"
        assert results["waiter"] == "value"
        assert ident not in data_module._INFLIGHT
        publish_failures = sorted(
            record.getMessage().split(" for ")[0]
            for record in caplog.records
            if record.levelno == logging.WARNING and "publish failed" in record.msg
        )
        assert publish_failures == [
            "_shared_build publish failed",
            "_shared_build waiter publish failed",
        ]

    def test_a_failed_lookup_is_only_a_miss_and_logs_at_debug(self, caplog):
        """A lookup that fails is a miss — the build goes ahead — so it stays at
        DEBUG; only a failed publish, which silently stops the caching, warns."""
        caplog.set_level(logging.DEBUG, logger=data_module.__name__)

        def raising_lookup():
            raise RuntimeError("boom")

        assert _shared_build(("s", "lookup-level"), lambda: 1, lookup=raising_lookup)
        (record,) = [r for r in caplog.records if "lookup failed" in r.msg]
        assert record.levelno == logging.DEBUG

    def test_a_raising_lookup_still_builds_and_cleans_up(self, monkeypatch):
        """A raising `lookup` is treated as a miss — logged, then built normally —
        never left to skip the cleanup."""
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        ident = ("s", "raising-lookup")
        calls = []

        def raising_lookup():
            raise RuntimeError("boom")

        def build():
            calls.append(1)
            return "value"

        result = _shared_build(ident, build, lookup=raising_lookup)

        assert result == "value"
        assert calls == [1]
        assert ident not in data_module._INFLIGHT

    def test_waiting_on_a_build_in_flight_counts_as_work(self, monkeypatch):
        """A rerun that lands on another run's build waits for it, and
        the owner's reports go to the owner's task — so the waiter reports once
        itself, or a gated card over the wait (the Corpus measures) never shows."""
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        ident = ("s", "waiting-is-work")
        registered, release = threading.Event(), threading.Event()
        waiting_task = progress.Task(("t", "waiter"), title="Computing")

        def build():
            registered.set()
            release.wait()
            return "measures"

        def waiter_call():
            token = progress.activate(waiting_task)
            try:
                _shared_build(ident, _must_not_run)
            finally:
                progress.deactivate(token)

        owner = _run_daemon(lambda: _shared_build(ident, build))
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")
            entry = data_module._INFLIGHT[ident]
            waiter = _run_daemon(waiter_call)
            _wait_or_fail(entry.done.waiting, msg="waiter never reached done.wait()")
            worked_while_waiting = waiting_task.worked
        _join_or_fail(owner)
        _join_or_fail(waiter)
        assert worked_while_waiting is True

    def test_a_cancelled_waiter_stops_before_it_waits(self, monkeypatch):
        """The waiter's report is a cancel checkpoint too: a waiter whose own task
        was cancelled stops at once instead of waiting out a build it no longer
        wants."""
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        ident = ("s", "cancelled-waiter")
        registered, release = threading.Event(), threading.Event()
        cancelled_task = progress.Task(("t", "cancelled-waiter"), title="Computing")
        cancelled_task.cancel()
        raised = []

        def build():
            registered.set()
            release.wait()
            return "measures"

        def waiter_call():
            token = progress.activate(cancelled_task)
            try:
                _shared_build(ident, _must_not_run)
            except progress.Cancelled as exc:
                raised.append(exc)
            finally:
                progress.deactivate(token)

        owner = _run_daemon(lambda: _shared_build(ident, build))
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")
            entry = data_module._INFLIGHT[ident]
            waiter = _run_daemon(waiter_call)
            # Joined while the owner is still building: it did not wait for it.
            waiter.join(timeout=2)
            finished_first = not waiter.is_alive()
            waited = entry.done.waiting.is_set()
        _join_or_fail(owner)
        _join_or_fail(waiter)
        assert finished_first and not waited
        assert raised

    def test_a_waiter_on_the_owners_own_task_leaves_its_count(self, monkeypatch):
        """A rerun that joined the load's task (the dataset card's explicit key)
        and then waits on that load's build reports into the very task the
        owner is counting in — which must not wipe the owner's live count."""
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        ident = ("s", "joined-waiter")
        registered, release = threading.Event(), threading.Event()
        shared = progress.Task(("t", "joined-waiter"), title="Normalizing")

        def build():
            progress.report(1, 3, detail="fixations")
            registered.set()
            release.wait()
            return "normalized"

        def under_the_shared_task(call):
            def run():
                token = progress.activate(shared)
                try:
                    call()
                finally:
                    progress.deactivate(token)

            return run

        owner = _run_daemon(under_the_shared_task(lambda: _shared_build(ident, build)))
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")
            entry = data_module._INFLIGHT[ident]
            waiter = _run_daemon(
                under_the_shared_task(lambda: _shared_build(ident, _must_not_run))
            )
            _wait_or_fail(entry.done.waiting, msg="waiter never reached done.wait()")
            snap = shared.snapshot()
        _join_or_fail(owner)
        _join_or_fail(waiter)
        assert (snap.done, snap.total, snap.detail) == (1, 3, "fixations")


@pytest.mark.timeout(_THREAD_TEST_TIMEOUT)
class TestFrameCacheSharesInFlightBuilds:
    """`frame_cache` itself — not just `_shared_build` directly — shares one build
    in flight across two threads asking for the same slot and key, in the same
    bare-mode session store."""

    def test_two_threads_share_one_build(self, monkeypatch):
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        slot, key = "t_wiring_share", "k"
        registered = threading.Event()
        release = threading.Event()
        calls = []

        def build():
            calls.append(1)
            registered.set()
            release.wait()
            return _frame()

        results = {}
        owner = _run_daemon(
            lambda: results.__setitem__("owner", frame_cache(slot, key, build))
        )
        with _released_afterward(release):
            _wait_or_fail(registered, msg="owner never started building")

            store = st.session_state.setdefault(data_module._FRAME_CACHE_KEY, {})
            entry = data_module._INFLIGHT[(id(store), slot, key)]

            waiter = _run_daemon(
                lambda: results.__setitem__(
                    "waiter", frame_cache(slot, key, _must_not_run)
                )
            )
            _wait_or_fail(entry.done.waiting, msg="waiter never reached done.wait()")
        _join_or_fail(owner)
        _join_or_fail(waiter)

        assert len(calls) == 1
        assert results["owner"] is results["waiter"]


def test_a_stopped_sessions_build_still_lands_in_the_store(monkeypatch):
    """End to end: `timed()`'s log line runs *after* the build finishes, and an
    abandoned run's StopException raised there must not throw the
    just-finished result away before `frame_cache` can store it."""
    from streamlit.runtime.scriptrunner import StopException

    from scanpath_studio.ui import debug_log

    debug_log.install_log_capture()

    def _stopped():
        raise StopException()

    monkeypatch.setattr(debug_log, "_buffer", _stopped)
    slot, key = "t_stopped_session", "k"
    built = _frame()

    def build():
        with debug_log.timed("build"):
            pass
        return built

    result = frame_cache(slot, key, build)
    assert result is built
    store = st.session_state[data_module._FRAME_CACHE_KEY]
    assert store.get(slot) == (key, built)


@pytest.mark.timeout(_THREAD_TEST_TIMEOUT)
class TestLatestRequestWins:
    """A build a newer request already superseded must not clobber that newer result
    when it finally finishes — its own caller still gets its value, but the shared
    store does not."""

    def test_forgetting_a_slot_releases_an_inflight_build(self):
        slot = "t_forgotten"
        building = threading.Event()
        release = threading.Event()

        def build():
            building.set()
            release.wait()
            return "old"

        thread = _run_daemon(lambda: frame_cache(slot, None, build))
        with _released_afterward(release):
            _wait_or_fail(building, msg="the build never started")
            data_module.forget_frame_cache(slot)
        _join_or_fail(thread)

        assert frame_cache(slot, None, lambda: "new") == "new"

    def test_a_slow_earlier_build_does_not_clobber_a_newer_one(self, monkeypatch):
        """K_A is slow and in flight; K_B is requested (a fresh, independent
        build — a different ident) and answered while A is still running;
        A's late finish must not overwrite K_B's entry."""
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        slot = "t_latest_a"
        registered = threading.Event()
        release = threading.Event()
        calls = []

        def build_a():
            calls.append("a")
            registered.set()
            release.wait()
            return "value_a"

        results = {}
        t_a = _run_daemon(
            lambda: results.__setitem__("a", frame_cache(slot, "K_A", build_a))
        )
        with _released_afterward(release):
            _wait_or_fail(registered, msg="A never started building")

            results["b"] = frame_cache(slot, "K_B", lambda: "value_b")
            assert results["b"] == "value_b"
        _join_or_fail(t_a)
        assert results["a"] == "value_a"  # still returned to A's own caller

        rebuilt = []
        hit = frame_cache(slot, "K_B", lambda: rebuilt.append(1) or "value_b_2")
        assert hit == "value_b"
        assert rebuilt == []  # a hit — the store still holds K_B, not K_A

    def test_a_hit_refreshes_the_latest_request_marker(self, monkeypatch):
        """K_B is already the stored entry; K_A starts a slow, independent
        build; K_B is requested again while A is in flight (a HIT, but it
        must still refresh "latest request") — A's later finish must still
        be dropped."""
        monkeypatch.setattr(data_module, "_InFlight", _FlagWaitInFlight)
        slot = "t_latest_b"

        frame_cache(slot, "K_B", lambda: "value_b")

        registered = threading.Event()
        release = threading.Event()
        calls = []

        def build_a():
            calls.append("a")
            registered.set()
            release.wait()
            return "value_a"

        results = {}
        rebuilt = []
        t_a = _run_daemon(
            lambda: results.__setitem__("a", frame_cache(slot, "K_A", build_a))
        )
        with _released_afterward(release):
            _wait_or_fail(registered, msg="A never started building")

            hit = frame_cache(
                slot, "K_B", lambda: rebuilt.append(1) or "should not run"
            )
            assert hit == "value_b"
            assert rebuilt == []
        _join_or_fail(t_a)
        assert results["a"] == "value_a"

        final = frame_cache(slot, "K_B", lambda: rebuilt.append(1) or "should not run")
        assert final == "value_b"
        assert rebuilt == []


class _CountedCorpus:
    """A stand-in for a public corpus, counting how often it is read."""

    def __init__(self) -> None:
        self.reads = 0

    def __call__(self, _source, _root: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        self.reads += 1
        return (
            pd.DataFrame({"text": ["a", "b"], "x": [1.0, 2.0]}),
            pd.DataFrame({"x": [1.0, 2.0], "duration": [200, 210]}),
        )


@pytest.fixture
def counted_corpus(monkeypatch):
    from scanpath_studio.ui import data_source

    corpus = _CountedCorpus()
    monkeypatch.setattr(data_source.Public, "load", lambda *args: corpus(*args))
    data_source.clear_shared_frames()
    yield corpus
    data_source.clear_shared_frames()


def test_a_public_corpus_is_read_once_and_shared(counted_corpus):
    """Clearing `st.cache_data` stands for its size budget evicting everything:
    the corpus must survive it, or each rerun reads the files again."""
    import streamlit as st

    from scanpath_studio.ui import data_source

    source = data_source.Public("Corpus")
    words, fixations = data_source.editable_public_frames(source, "folder")
    st.cache_data.clear()
    again, fixations_again = data_source.editable_public_frames(source, "folder")
    assert counted_corpus.reads == 1
    assert again is not words
    assert np.shares_memory(again["x"].to_numpy(), words["x"].to_numpy())
    data_module.adopt_source(words, fixations)
    data_module.adopt_source(again, fixations_again)
    assert isinstance(data_module.frame_fingerprint(words), data_module.Assigned)
    assert data_module.frame_fingerprint(again) == data_module.frame_fingerprint(words)
    assert data_module.frame_fingerprint(fixations) != data_module.frame_fingerprint(
        words
    )


def test_a_write_to_a_public_corpus_stays_in_the_callers_frames(counted_corpus):
    from scanpath_studio.ui import data_source

    source = data_source.Public("Corpus")
    words, _ = data_source.editable_public_frames(source, "folder")
    words.loc[0, "x"] = -1.0
    words["extra"] = 1
    fresh, _ = data_source.editable_public_frames(source, "folder")
    assert fresh["x"].tolist() == [1.0, 2.0]
    assert "extra" not in fresh


def test_clearing_the_computation_cache_drops_a_public_corpus(counted_corpus):
    from scanpath_studio.ui import app, data_source

    source = data_source.Public("Corpus")
    data_source.editable_public_frames(source, "folder")
    app.clear_computation_cache()
    data_source.editable_public_frames(source, "folder")
    assert counted_corpus.reads == 2


def test_every_compared_dataset_stays_loaded(monkeypatch):
    """B, C and D can each come from another dataset, all read on every rerun."""
    from scanpath_studio.dataio import onestop
    from scanpath_studio.ui import data_source

    reads: list[str] = []

    def load(source, _root: str) -> tuple[pd.DataFrame, pd.DataFrame]:
        reads.append(source.label)
        return made_up_study.read_tables()[:2]

    monkeypatch.setattr(data_source.Public, "load", load)
    monkeypatch.setattr(
        data_source.Public,
        "found",
        lambda _self: (onestop.ONESTOP, onestop.ONESTOP.datasets[0]),
    )
    data_source.clear_shared_frames()
    compared = [data_source.Public(name) for name in "BCD"]
    for source in compared * 2:
        data_source._comparison_frames(source, "folder")
    data_source.clear_shared_frames()
    assert reads == ["B", "C", "D"]
