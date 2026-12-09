"""The recovery cache, driven by several sessions at once against a model.

`tests/test_persistence.py` pins hand-picked sequences. Here Hypothesis drives
two or three tabs and a script over one cache folder, in any order: each tab
opens (restores), annotates, adds or drops a dataset, saves, or crashes in the
middle of a save; a script stores or removes a dataset, and the cache can be
cleared. A small model says what each step must do, and after every step:

- the manifest parses, and every file it names exists;
- a save either publishes this tab's work merged into what is on disk, or is
  refused and changes nothing — refused as a conflict exactly when another
  session changed the shared work since this tab last read it, or when two
  sessions changed the same reading's annotation;
- what a fresh session restores is the model's datasets and annotations.
"""

from __future__ import annotations

import itertools
import json
import shutil
import tempfile
from pathlib import Path
from unittest import mock

import pandas as pd
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    Bundle,
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)

import scanpath_studio.annotations as ann
from scanpath_studio import persistence
from scanpath_studio.annotations import ANNOTATIONS_STATE_KEY
from scanpath_studio.constants import DATASET_ALIASES_KEY
from scanpath_studio.dataset_identity import dataset_share_id

# The dataset every tab has on screen, which owns its annotations.
_SHOWN = "Pilot"
_TABS = 3
# A trial and a screen. Few, so two tabs often edit the same one.
_TRIAL = ("01", "a")
_SCREEN = ("02", "a", "s1")
_ENTRIES = [
    {"star": True, "tags": ["Review"], "note": ""},
    {"star": False, "tags": [], "note": "Check the second fixation."},
]
# Datasets a tab adds in the app, and the one a script stores.
_APP_DATASETS = ["A", "B"]
_SCRIPT_DATASET = "Lab"


def _payload(seed: int) -> dict:
    return {
        "words": pd.DataFrame({"trial_id": ["t1"], "word_id": [seed]}),
        "fixations": pd.DataFrame({"trial_id": ["t1"], "duration_ms": [120]}),
        "raw_gaze": pd.DataFrame(),
    }


def _merge(base: dict, local: dict, disk: dict) -> dict | None:
    """The three-way merge by reading, from its definition: a reading this tab
    did not change keeps the disk's entry; one it changed takes its own,
    unless another session changed it too, differently — a conflict (None)."""
    result = dict(disk)
    for key in base.keys() | local.keys():
        mine, old, saved = local.get(key), base.get(key), disk.get(key)
        if mine == old:
            continue
        if saved not in (old, mine):
            return None
        if mine is None:
            result.pop(key, None)
        else:
            result[key] = mine
    return result


class _Tab:
    """One browser tab's session and what the model expects it to hold."""

    def __init__(self) -> None:
        self.state: dict | None = None
        self.seen: tuple | None = None  # the shared work it last read
        self.base: dict = {}  # its annotations as last read or saved
        self.local: dict = {}
        # Each dataset it holds → the write its tables came from (None: added
        # in this tab, not saved yet).
        self.datasets: dict[str, int | None] = {}
        self.saved: tuple | None = None  # (local, datasets) at its last save
        self.ids: bool = False  # whether its session holds a share-ID table

    def snapshot(self) -> tuple:
        return (dict(self.local), frozenset(self.datasets.items()))


class AnnotatingTabs(RuleBasedStateMachine):
    """Tabs that only open, annotate and save: their saves merge or conflict."""

    tabs = Bundle("tabs")

    def __init__(self) -> None:
        super().__init__()
        self.root = Path(tempfile.mkdtemp(prefix="scanpath-model-"))
        self.writes = itertools.count(1)
        # The model of the cache on disk. The work every tab shares is its
        # datasets, each named with the write its tables came from: a save
        # is stale when that differs from what the tab last read, whatever
        # happened in between. None while there is no manifest.
        self.exists = False
        self.annotations: dict = {}
        self.datasets: dict[str, int] = {}
        # A script's store gives the cache a table of share IDs, which
        # outlives the dataset (empty once it is removed): shared work too.
        self.ids = False
        self.open: list[_Tab] = []

    def teardown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    # --- reading the cache -------------------------------------------------

    def _manifest_bytes(self) -> bytes | None:
        path = self.root / "manifest.json"
        return path.read_bytes() if path.exists() else None

    def _files(self) -> set[str]:
        return {
            path.relative_to(self.root).as_posix()
            for path in self.root.rglob("*")
            if path.is_file() and not path.name.startswith(".")
        }

    def _restore(self) -> tuple[dict, bool]:
        session: dict = {"data_source_choice": _SHOWN}
        restored = persistence.restore_state(session, self.root)
        ann.activate_dataset(session, _SHOWN)
        return session, restored

    @property
    def revision(self) -> tuple | None:
        if not self.exists:
            return None
        return frozenset(self.datasets.items()), self.ids

    @staticmethod
    def _names(session: dict) -> set[str]:
        aliases = session.get(DATASET_ALIASES_KEY) or {}
        return {aliases.get(token, token) for token in session.get("_datasets", {})}

    # --- tabs ----------------------------------------------------------------

    @initialize(target=tabs)
    def first_tab(self):
        """The app has run here before: tabs open on a saved cache, as they
        usually do, so two of them can race on the same copy."""
        session, _ = self._restore()
        assert persistence.save_state(session, self.root)
        self.exists = True
        return self._open_tab()

    @precondition(lambda self: len(self.open) < _TABS)
    @rule(target=tabs)
    def another_tab(self):
        return self._open_tab()

    def _open_tab(self) -> _Tab:
        tab = _Tab()
        self.open.append(tab)
        self._reopen(tab)
        return tab

    @rule(tab=tabs)
    def reload(self, tab):
        """A reload: the tab's session starts over from the cache."""
        self._reopen(tab)

    def _reopen(self, tab: _Tab) -> None:
        tab.state, _ = self._restore()
        tab.seen = self.revision
        tab.base = dict(self.annotations)
        tab.local = dict(self.annotations)
        tab.datasets = dict(self.datasets)
        tab.ids = self.ids
        tab.saved = None
        assert dict(tab.state[ANNOTATIONS_STATE_KEY]) == self.annotations
        assert self._names(tab.state) == set(self.datasets)

    # Annotating has two rules, and adding and dropping a dataset one, so
    # tabs edit notes more often than they change the shared work: what
    # makes their saves merge, or meet in a conflict.
    @rule(tab=tabs, entry=st.none() | st.sampled_from(_ENTRIES))
    def annotate_a_trial(self, tab, entry):
        self._annotate(tab, _TRIAL, entry)

    @rule(tab=tabs, entry=st.none() | st.sampled_from(_ENTRIES))
    def annotate_a_screen(self, tab, entry):
        self._annotate(tab, _SCREEN, entry)

    def _annotate(self, tab, reading, entry):
        store = tab.state[ANNOTATIONS_STATE_KEY]
        if entry is None:
            store.pop(reading, None)
            tab.local.pop(reading, None)
        else:
            store[reading] = dict(entry)
            tab.local[reading] = dict(entry)

    @rule(tab=tabs)
    def save(self, tab):
        self._save(tab)

    # --- a script and the cache's own controls -------------------------------

    # --- what holds after every step -----------------------------------------

    def _save(self, tab: _Tab) -> None:
        before = self._manifest_bytes()
        unchanged = tab.saved == tab.snapshot()
        merged = _merge(tab.base, tab.local, self.annotations)
        stale = tab.seen != self.revision
        try:
            published = persistence.save_state(tab.state, self.root)
        except persistence.AnnotationConflictError:
            assert not stale and merged is None
            assert self._manifest_bytes() == before
            return
        except persistence.RecoveryConflictError:
            assert stale, "a tab that read the latest copy was refused"
            assert self._manifest_bytes() == before
            return
        if not published:
            assert unchanged, "a changed tab's save was skipped"
            assert self._manifest_bytes() == before
            return
        assert not stale, "a stale tab overwrote newer saved work"
        assert merged is not None, "a conflicting annotation was overwritten"
        self.annotations = merged
        self.datasets = {
            name: write if write is not None else next(self.writes)
            for name, write in tab.datasets.items()
        }
        self.exists = True
        self.ids = tab.ids
        tab.datasets = dict(self.datasets)
        tab.seen = self.revision
        tab.base = dict(tab.local)
        tab.saved = tab.snapshot()

    @invariant()
    def the_manifest_parses_and_names_only_files_that_exist(self):
        text = self._manifest_bytes()
        if text is None:
            return
        manifest = json.loads(text)
        assert isinstance(manifest, dict)
        for relative in persistence._manifest_references(self.root, manifest):
            assert (self.root / relative).is_file(), relative

    @invariant()
    def a_fresh_session_restores_the_model(self):
        session, restored = self._restore()
        assert restored == (self.revision is not None) or not self.datasets
        assert self._names(session) == set(self.datasets)
        assert dict(session[ANNOTATIONS_STATE_KEY]) == self.annotations


class RecoveryCache(AnnotatingTabs):
    """Every operation at once: tabs also add and drop datasets and crash
    mid-save, a script stores and removes one, and the cache is cleared."""

    # Annotating has two rules and adding and dropping a dataset one, so
    # tabs edit notes more often than they change the shared work.
    @rule(tab=AnnotatingTabs.tabs, name=st.sampled_from(_APP_DATASETS))
    def add_or_drop_a_dataset(self, tab, name):
        if name in tab.datasets:
            del tab.state["_datasets"][name]
            del tab.datasets[name]
        else:
            tab.state.setdefault("_datasets", {})[name] = _payload(len(name))
            dataset_share_id(tab.state, name)  # as the Add-dataset wizard does
            tab.datasets[name] = None
            tab.ids = True

    @rule(tab=AnnotatingTabs.tabs)
    def crash_before_the_swap(self, tab):
        """The tab adds a dataset and the process dies writing the new
        manifest: the cache is the old one, and the tables the save wrote are
        gone with it."""
        if "C" not in tab.datasets:
            tab.state.setdefault("_datasets", {})["C"] = _payload(3)
            dataset_share_id(tab.state, "C")
            tab.datasets["C"] = None
            tab.ids = True
        real = persistence._atomic_text

        def dies(source, destination):
            if destination.name == "manifest.json":
                raise OSError("Killed")
            real(source, destination)

        before = self._manifest_bytes()
        files = self._files()
        with mock.patch.object(persistence, "_atomic_text", dies):
            try:
                published = persistence.save_state(tab.state, self.root)
            except (OSError, persistence.RecoveryConflictError):
                pass
            else:
                assert not published, "a save that publishes nothing succeeded"
        assert self._manifest_bytes() == before
        assert self._files() == files, "a failed save left its files behind"

    @rule()
    def a_script_stores_or_removes_a_dataset(self):
        if _SCRIPT_DATASET in self.datasets:
            persistence.remove_stored_dataset(_SCRIPT_DATASET, root=self.root)
            del self.datasets[_SCRIPT_DATASET]
        else:
            persistence.store_dataset(_payload(7), _SCRIPT_DATASET, root=self.root)
            self.datasets[_SCRIPT_DATASET] = next(self.writes)
            self.exists = self.ids = True

    @rule()
    def clear_the_cache(self):
        persistence.forget_state(self.root)
        self.exists = self.ids = False
        self.annotations = {}
        self.datasets = {}


_MODEL_SETTINGS = settings(
    max_examples=150,
    stateful_step_count=25,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
AnnotatingTabs.TestCase.settings = _MODEL_SETTINGS
RecoveryCache.TestCase.settings = _MODEL_SETTINGS
test_tabs_annotating_one_cache_merge_or_conflict = AnnotatingTabs.TestCase
test_the_recovery_cache_keeps_every_sessions_work = RecoveryCache.TestCase


_STORE = st.dictionaries(
    st.sampled_from([_TRIAL, _SCREEN, ("03", "b")]),
    st.sampled_from(_ENTRIES),
    max_size=3,
)


def _payload_of(store: dict) -> dict:
    return (
        {"datasets": {_SHOWN: ann.store_to_records(store)}}
        if store
        else {"datasets": {}}
    )


def _store_of(payload: dict) -> dict:
    return ann.records_to_store((payload.get("datasets") or {}).get(_SHOWN, []))


@given(_STORE, _STORE, _STORE)
def test_the_annotation_merge_follows_its_definition(base, local, disk):
    """Whatever three copies hold, the cache's merge keeps every reading this
    tab left alone as the disk has it, takes this tab's edit of any other,
    and refuses exactly when another session edited the same reading
    differently."""
    expected = _merge(base, local, disk)
    try:
        merged = persistence._merge_saved_annotations(
            _payload_of(base), _payload_of(local), _payload_of(disk)
        )
    except persistence.AnnotationConflictError:
        assert expected is None
        return
    assert expected is not None
    assert _store_of(merged) == expected


@given(_STORE, _STORE)
def test_merging_without_an_edit_on_one_side_keeps_the_other(base, edited):
    """No edit here keeps the disk's; no edit there keeps this tab's."""
    merge = persistence._merge_saved_annotations
    assert (
        _store_of(merge(_payload_of(base), _payload_of(base), _payload_of(edited)))
        == edited
    )
    assert (
        _store_of(merge(_payload_of(base), _payload_of(edited), _payload_of(base)))
        == edited
    )
