"""The recovery cache, driven by several sessions at once against a model.

`tests/test_persistence.py` pins hand-picked sequences. Here Hypothesis drives
two or three tabs and a script over one cache folder, in any order: each tab
opens (restores), annotates, changes a view setting, adds or drops a dataset,
saves, or crashes in the middle of a save; a script stores or removes a
dataset, and the cache can be cleared. A small model says what each step must
do, and after every step:

- the manifest parses, and every file it names exists;
- a save either publishes this tab's work merged into what is on disk, or is
  refused and changes nothing — refused as a conflict exactly when another
  session changed the shared work since this tab last read it, or when two
  sessions changed the same reading's annotation; a view setting is each
  tab's own, and the last save wins it;
- what a fresh session restores is the model's datasets, with the tables of
  the write each came from, annotations and view setting.

The shared work the model changes is the datasets and their share IDs. The
other shared keys (display names, descriptions, designs, metadata tables) go
through the same check and are not changed here.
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

import scanpath_studio.dataio.annotations as ann
from scanpath_studio.dataio import persistence
from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY
from scanpath_studio.dataio.dataset_identity import (
    DATASET_IDS_KEY,
    dataset_share_id,
    forget_dataset_identity,
)
from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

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
# A view setting each tab keeps for itself.
_VIEW_KEY = "global_base_font_size"
_VIEW_VALUES = [12, 16]


def _payload(seed: int) -> dict:
    """A dataset's tables, told apart by ``seed``: the write they came from."""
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
        # Each dataset it holds → the write its tables came from.
        self.datasets: dict[str, int] = {}
        # Its share-ID table: the datasets it names, each with the add that
        # minted its ID; None while the session has none.
        self.ids: dict[str, int] | None = None
        self.view: int | None = None
        self.saved: tuple | None = None  # what it held at its last save

    def snapshot(self) -> tuple:
        return (
            dict(self.local),
            frozenset(self.datasets.items()),
            frozenset((self.ids or {}).items()),
            self.view,
        )


class AnnotatingTabs(RuleBasedStateMachine):
    """Tabs that only open, annotate and save: their saves merge or conflict."""

    tabs = Bundle("tabs")

    def __init__(self) -> None:
        super().__init__()
        self.root = Path(tempfile.mkdtemp(prefix="scanpath-model-"))
        self.writes = itertools.count(1)
        # The model of the cache on disk. The work every tab shares is its
        # datasets, each named with the write its tables came from, and its
        # share-ID table: a save is stale when they differ from what the tab
        # last read, whatever happened in between.
        self.exists = False
        self.annotations: dict = {}
        self.datasets: dict[str, int] = {}
        self.ids: dict[str, int] | None = None
        self.view: int | None = None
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
            if path.is_file()
        }

    def _restore(self) -> tuple[dict, bool]:
        session: dict = {"data_source_choice": _SHOWN}
        restored = persistence.restore_state(session, self.root)
        ann.activate_dataset(session, _SHOWN)
        return session, restored

    @property
    def revision(self) -> tuple | None:
        """The shared work on disk; None while there is no manifest."""
        if not self.exists:
            return None
        # An emptied table is no shared work, as no table is.
        ids = frozenset(self.ids.items()) if self.ids else None
        return frozenset(self.datasets.items()), ids

    @staticmethod
    def _writes(session: dict) -> dict[str, int]:
        """Each restored dataset's name → the write its tables came from."""
        aliases = session.get(DATASET_ALIASES_KEY) or {}
        return {
            aliases.get(token, token): int(payload["words"]["word_id"].iloc[0])
            for token, payload in session.get("_datasets", {}).items()
        }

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
        tab.ids = None if self.ids is None else dict(self.ids)
        tab.view = self.view
        tab.saved = None
        assert dict(tab.state[ANNOTATIONS_STATE_KEY]) == self.annotations
        assert self._writes(tab.state) == self.datasets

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

    @rule(tab=tabs, value=st.sampled_from(_VIEW_VALUES))
    def change_the_view(self, tab, value):
        tab.state[_VIEW_KEY] = value
        tab.view = value

    @rule(tab=tabs)
    def save(self, tab):
        self._save(tab)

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
        self.datasets = dict(tab.datasets)
        self.ids = None if tab.ids is None else dict(tab.ids)
        self.view = tab.view
        self.exists = True
        tab.seen = self.revision
        tab.base = dict(tab.local)
        tab.saved = tab.snapshot()

    # --- what holds after every step -----------------------------------------

    @invariant()
    def the_manifest_parses_and_names_only_files_that_exist(self):
        text = self._manifest_bytes()
        if text is None:
            return
        manifest = json.loads(text)
        assert isinstance(manifest, dict)
        # Read from the JSON itself, not with the code's own reference walker.
        for relative in _file_names(manifest):
            assert (self.root / relative).is_file(), relative

    @invariant()
    def a_fresh_session_restores_the_model(self):
        session, restored = self._restore()
        assert restored == self.exists
        assert self._writes(session) == self.datasets
        assert dict(session[ANNOTATIONS_STATE_KEY]) == self.annotations
        assert session.get(_VIEW_KEY) == self.view
        assert (session.get(DATASET_IDS_KEY) is not None) == (self.ids is not None)


def _file_names(node: object) -> set[str]:
    """Every file a manifest names: each ``file`` value, at any depth."""
    if isinstance(node, dict):
        names = {node["file"]} if isinstance(node.get("file"), str) else set()
        for value in node.values():
            names |= _file_names(value)
        return names
    if isinstance(node, list):
        return set().union(*(_file_names(value) for value in node))
    return set()


class RecoveryCache(AnnotatingTabs):
    """Every operation at once: tabs also add and drop datasets and crash
    mid-save, a script stores and removes one, and the cache is cleared."""

    # Annotating has two rules, and adding, dropping and editing a dataset
    # two, so tabs edit notes as often as they change the shared work.
    @rule(tab=AnnotatingTabs.tabs, name=st.sampled_from(_APP_DATASETS))
    def add_or_drop_a_dataset(self, tab, name):
        if name in tab.datasets:
            # As ✕ Remove does: the dataset goes, with its name and share ID.
            del tab.state["_datasets"][name]
            forget_dataset_identity(tab.state, name)
            del tab.datasets[name]
            if tab.ids is not None:
                tab.ids.pop(name, None)
        else:
            self._add(tab, name)

    @rule(tab=AnnotatingTabs.tabs, name=st.sampled_from(_APP_DATASETS))
    def edit_a_dataset(self, tab, name):
        """As ✏️ Edit dataset does: new tables under the same name and ID."""
        if name in tab.datasets:
            write = next(self.writes)
            tab.state["_datasets"][name] = _payload(write)
            tab.datasets[name] = write

    def _add(self, tab: _Tab, name: str) -> None:
        """As the Add-dataset wizard does: the tables, and a share ID."""
        write = next(self.writes)
        tab.state.setdefault("_datasets", {})[name] = _payload(write)
        dataset_share_id(tab.state, name)
        tab.datasets[name] = write
        tab.ids = {**(tab.ids or {}), name: write}

    @rule(tab=AnnotatingTabs.tabs)
    def crash_before_the_swap(self, tab):
        """The tab adds a dataset and the process dies writing the new
        manifest: the cache is the old one, and the tables the save wrote are
        gone with it."""
        if "C" not in tab.datasets:
            self._add(tab, "C")
        real = persistence._atomic_text

        def dies(source, destination):
            if destination.name == "manifest.json":
                raise OSError("Killed")
            real(source, destination)

        before = self._manifest_bytes()
        files = self._files()
        stale = tab.seen != self.revision
        with mock.patch.object(persistence, "_atomic_text", dies):
            try:
                published = persistence.save_state(tab.state, self.root)
            except OSError:
                pass
            except persistence.AnnotationConflictError:
                merged = _merge(tab.base, tab.local, self.annotations)
                assert not stale and merged is None
            except persistence.RecoveryConflictError:
                assert stale, "a tab that read the latest copy was refused"
            else:
                assert not published, "a save that publishes nothing succeeded"
        assert self._manifest_bytes() == before
        assert self._files() == files, "a failed save left its files behind"

    @rule()
    def a_script_stores_or_removes_a_dataset(self):
        if _SCRIPT_DATASET in self.datasets:
            persistence.remove_stored_dataset(_SCRIPT_DATASET, root=self.root)
            del self.datasets[_SCRIPT_DATASET]
            # Its share ID goes with it, and the table too once it is empty.
            if self.ids is not None:
                self.ids.pop(_SCRIPT_DATASET, None)
                self.ids = self.ids or None
        else:
            write = next(self.writes)
            persistence.store_dataset(_payload(write), _SCRIPT_DATASET, root=self.root)
            self.datasets[_SCRIPT_DATASET] = write
            self.ids = {**(self.ids or {}), _SCRIPT_DATASET: write}
            self.exists = True

    @rule()
    def clear_the_cache(self):
        persistence.forget_state(self.root)
        self.exists = False
        self.ids = self.view = None
        self.annotations = {}
        self.datasets = {}


# The weekly `thorough` profile draws more sequences than a PR's run.
_MODEL_SETTINGS = settings(
    max_examples=max(150, settings.default.max_examples * 3 // 2),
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


def _replay(machine: AnnotatingTabs, *steps) -> None:
    """Run ``steps`` on ``machine``, each followed by every invariant."""
    try:
        for step in steps:
            step()
            machine.the_manifest_parses_and_names_only_files_that_exist()
            machine.a_fresh_session_restores_the_model()
    finally:
        machine.teardown()


def test_a_tab_that_read_a_dataset_before_it_was_written_again_is_stale():
    """A is dropped and added again, by name the same dataset: a tab that
    read the first A must not write its tables over the second."""
    cache = RecoveryCache()
    one: list[_Tab] = []
    two: list[_Tab] = []
    _replay(
        cache,
        lambda: one.append(cache.first_tab()),
        lambda: cache.add_or_drop_a_dataset(one[0], "A"),
        lambda: cache.save(one[0]),
        lambda: two.append(cache.another_tab()),
        lambda: cache.add_or_drop_a_dataset(one[0], "A"),
        lambda: cache.save(one[0]),
        lambda: cache.add_or_drop_a_dataset(one[0], "A"),
        lambda: cache.save(one[0]),
        lambda: cache.annotate_a_trial(two[0], _ENTRIES[0]),
        lambda: cache.save(two[0]),
    )


def test_a_dropped_dataset_takes_its_share_id_with_it():
    """Removing a dataset forgets its share ID, so a tab that opened before
    the add and the removal saves as if neither had happened."""
    cache = RecoveryCache()
    tabs: list[_Tab] = []
    _replay(
        cache,
        lambda: tabs.append(cache.first_tab()),
        cache.a_script_stores_or_removes_a_dataset,
        lambda: cache.reload(tabs[0]),
        lambda: cache.add_or_drop_a_dataset(tabs[0], "A"),
        lambda: cache.add_or_drop_a_dataset(tabs[0], "A"),
        lambda: tabs.append(cache.another_tab()),
        lambda: cache.save(tabs[0]),
        lambda: cache.save(tabs[1]),
    )


def test_a_script_that_stores_and_removes_a_dataset_leaves_open_tabs_current():
    """Stored and removed again from a script, a dataset leaves no empty
    share-ID table behind, so a tab that opened before both still saves."""
    cache = RecoveryCache()
    tabs: list[_Tab] = []
    _replay(
        cache,
        lambda: tabs.append(cache.first_tab()),
        lambda: cache.save(tabs[0]),
        lambda: cache.reload(tabs[0]),
        cache.a_script_stores_or_removes_a_dataset,
        cache.a_script_stores_or_removes_a_dataset,
        lambda: cache.save(tabs[0]),
    )


def test_an_emptied_share_id_table_is_no_change_to_the_saved_work():
    """✕ Remove leaves the share-ID table empty; a script's store and removal
    drops it. A tab that read the empty table still saves after both."""
    cache = RecoveryCache()
    tabs: list[_Tab] = []
    _replay(
        cache,
        lambda: tabs.append(cache.first_tab()),
        lambda: cache.add_or_drop_a_dataset(tabs[0], "A"),
        lambda: cache.save(tabs[0]),
        lambda: cache.add_or_drop_a_dataset(tabs[0], "A"),
        lambda: cache.save(tabs[0]),
        lambda: tabs.append(cache.another_tab()),
        cache.a_script_stores_or_removes_a_dataset,
        cache.a_script_stores_or_removes_a_dataset,
        lambda: cache.save(tabs[1]),
    )


def test_a_view_setting_is_each_tabs_own():
    """Another tab's saved view setting doesn't make this tab's save stale."""
    cache = AnnotatingTabs()
    tabs: list[_Tab] = []
    _replay(
        cache,
        lambda: tabs.append(cache.first_tab()),
        lambda: tabs.append(cache.another_tab()),
        lambda: cache.change_the_view(tabs[0], _VIEW_VALUES[0]),
        lambda: cache.save(tabs[0]),
        lambda: cache.annotate_a_trial(tabs[1], _ENTRIES[1]),
        lambda: cache.save(tabs[1]),
    )


def test_a_tab_that_read_a_dataset_before_an_edit_is_stale():
    """✏️ Edit dataset keeps the name and the share ID: a tab that read the
    tables before the edit must not write them back over it."""
    cache = RecoveryCache()
    tabs: list[_Tab] = []
    _replay(
        cache,
        lambda: tabs.append(cache.first_tab()),
        lambda: cache.add_or_drop_a_dataset(tabs[0], "A"),
        lambda: cache.save(tabs[0]),
        lambda: tabs.append(cache.another_tab()),
        lambda: cache.edit_a_dataset(tabs[0], "A"),
        lambda: cache.save(tabs[0]),
        lambda: cache.annotate_a_trial(tabs[1], _ENTRIES[0]),
        lambda: cache.save(tabs[1]),
    )
