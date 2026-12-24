"""Tests for the pure (non-Streamlit) core of the annotations module."""

from __future__ import annotations

import json

import pandas as pd
import pytest

import scanpath_studio.annotations as annotations_mod
from scanpath_studio import annotations_ui
from scanpath_studio.annotations import (
    deserialize,
    is_empty_entry,
    records_to_store,
    select_keys,
    serialize,
    store_to_records,
)


@pytest.mark.parametrize("mode", ["essentials", "full"])
def test_empty_annotations_only_explains_the_route_when_the_button_is_hidden(mode):
    from streamlit.testing.v1 import AppTest

    def app():
        from scanpath_studio.annotations_ui import render_dataset_annotations

        render_dataset_annotations([], dataset_name="Study")

    at = AppTest.from_function(app)
    at.session_state["ui_mode"] = mode
    at.run(timeout=30)
    assert not at.exception
    note = next(c.value for c in at.caption if "No annotations" in c.value)
    assert ("Scanpath View" in note) == (mode == "essentials")
    assert "Scanpath → Annotations" not in note
    assert (
        at.button(key="annotations_empty_open").label == "Open Scanpath → Annotations"
    )


def test_records_store_roundtrip():
    records = [
        {
            "participant_id": "p1",
            "trial_id": "t1",
            "star": True,
            "tags": ["a"],
            "note": "hi",
        },
        {
            "participant_id": "p2",
            "trial_id": "t9",
            "star": False,
            "tags": [],
            "note": "x",
        },
    ]
    store = records_to_store(records)
    assert store[("p1", "t1")] == {"star": True, "tags": ["a"], "note": "hi"}
    # Re-flattening yields the same logical content.
    again = records_to_store(store_to_records(store))
    assert again == store


def test_empty_entries_are_pruned():
    records = [
        {
            "participant_id": "p1",
            "trial_id": "t1",
            "star": False,
            "tags": [],
            "note": "  ",
        },
        {
            "participant_id": "p1",
            "trial_id": "t2",
            "star": True,
            "tags": [],
            "note": "",
        },
    ]
    store = records_to_store(records)
    assert ("p1", "t1") not in store  # all-empty entry dropped
    assert ("p1", "t2") in store
    assert is_empty_entry({"star": False, "tags": [], "note": ""}) is True


def test_normalize_dedups_sorts_tags_and_strips_note():
    store = records_to_store(
        [
            {
                "participant_id": "p",
                "trial_id": "t",
                "star": 1,
                "tags": ["b", "a", "a", " c "],
                "note": "  keep  ",
            }
        ]
    )
    entry = store[("p", "t")]
    assert entry["star"] is True
    assert entry["tags"] == ["a", "b", "c"]
    assert entry["note"] == "keep"


def test_serialize_deserialize_roundtrip():
    store = records_to_store(
        [
            {
                "participant_id": "p",
                "trial_id": "t",
                "star": True,
                "tags": ["x"],
                "note": "Relevé α",
            }
        ]
    )
    text = serialize(store)
    assert (
        deserialize(text)
        == deserialize("\ufeff" + text)
        == deserialize(text.encode("utf-8-sig"))
        == store
    )


def test_deserialize_accepts_bare_list():
    text = '[{"participant_id": "p", "trial_id": "t", "star": true, "tags": [], "note": ""}]'
    store = deserialize(text)
    assert store[("p", "t")]["star"] is True


def test_select_keys_filters():
    store = records_to_store(
        [
            {
                "participant_id": "p",
                "trial_id": "fav",
                "star": True,
                "tags": ["keep"],
                "note": "",
            },
            {
                "participant_id": "p",
                "trial_id": "exc",
                "star": False,
                "tags": ["To exclude"],
                "note": "",
            },
            {
                "participant_id": "p",
                "trial_id": "plain",
                "star": False,
                "tags": [],
                "note": "",
            },
        ]
    )
    keys = [("p", "fav"), ("p", "exc"), ("p", "plain")]

    assert select_keys(store, keys, favorites_only=True) == [("p", "fav")]
    assert select_keys(store, keys, required_tags=["keep"]) == [("p", "fav")]
    assert ("p", "exc") not in select_keys(store, keys, excluded_tags=["To exclude"])
    # No filters -> everything passes.
    assert select_keys(store, keys) == keys


# --- 🗂️ Data → Annotations ---------------------------------------------------


def _store_of_two_datasets():
    return {
        ("p1", "t1"): {"star": True, "tags": ["Review"], "note": ""},
        ("p1", "t1", "s2"): {"star": False, "tags": [], "note": "Screen two."},
        ("p9", "t9"): {"star": True, "tags": [], "note": "Another dataset."},
    }


def test_records_in_keeps_this_datasets_trials_and_their_screens():
    records = annotations_mod.records_in(_store_of_two_datasets(), {("p1", "t1")})
    assert [(r["participant_id"], r["trial_id"]) for r in records] == [
        ("p1", "t1"),
        ("p1", "t1"),
    ]
    assert {r.get("screen_id") for r in records} == {None, "s2"}


def test_merge_records_adds_matches_replaces_and_skips_the_rest():
    store = _store_of_two_datasets()
    applied, skipped = annotations_mod.merge_records(
        store,
        [
            {"participant_id": "p1", "trial_id": "t1", "note": "Newer."},
            {"participant_id": "p1", "trial_id": "t2", "star": True},
            {"participant_id": "elsewhere", "trial_id": "t1", "star": True},
        ],
        {("p1", "t1"), ("p1", "t2")},
    )
    assert (applied, skipped) == (2, 1)
    assert store[("p1", "t1")] == {"star": False, "tags": [], "note": "Newer."}
    assert store[("p1", "t2")]["star"] is True
    assert ("elsewhere", "t1") not in store


def test_drop_records_removes_exactly_the_named_entries():
    store = _store_of_two_datasets()
    removed = annotations_mod.drop_records(
        store,
        [{"participant_id": "p1", "trial_id": "t1", "screen_id": "s2"}],
    )
    assert removed == 1
    assert set(store) == {("p1", "t1"), ("p9", "t9")}


# --- The annotations belong to a dataset ---------------------------------------

KEY = annotations_mod.ANNOTATIONS_STATE_KEY
STAR = {"star": True, "tags": ["A tag"], "note": "A's note."}
NOTE = {"star": False, "tags": [], "note": "B's note."}


def _live(session):
    return session[KEY]


class TestPerDatasetStore:
    """Two datasets that reuse ``(participant, trial)`` ids keep their own."""

    def test_colliding_ids_do_not_share_a_star_a_tag_or_a_note(self):
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        annotations_mod.activate_dataset(session, "B")
        # The same ids on another dataset show nothing.
        assert _live(session) == {}
        assert select_keys(_live(session), [("p1", "t1")], favorites_only=True) == []
        session[KEY][("p1", "t1")] = dict(NOTE)
        annotations_mod.activate_dataset(session, "A")
        assert _live(session) == {("p1", "t1"): STAR}
        annotations_mod.activate_dataset(session, "B")
        assert _live(session) == {("p1", "t1"): NOTE}

    def test_a_switch_round_trips_and_only_a_change_swaps(self):
        session: dict = {}
        assert annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        assert not annotations_mod.activate_dataset(session, "A")
        assert annotations_mod.activate_dataset(session, "B")
        assert annotations_mod.activate_dataset(session, "A")
        assert _live(session) == {("p1", "t1"): STAR}
        # The selected dataset is never also in the store.
        assert "A" not in session[annotations_mod.DATASET_STORE_KEY]

    def test_a_swap_drops_the_trial_editors_widget_state(self):
        """Their keys carry the trial ids only, so a trial B shares would seed
        from A's values and write them into B's store."""
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session["annotrial_star_" + annotations_ui.widget_slug("p1", "t1")] = True
        session["annotrial_note_" + annotations_ui.widget_slug("p1", "t1")] = (
            "A's note."
        )
        annotations_mod.activate_dataset(session, "B")
        assert not [k for k in session if str(k).startswith("annotrial_")]

    def test_the_first_activation_adopts_what_the_store_holds(self):
        """A session with no owner yet — its first run, or a restored cache
        written before annotations were kept per dataset — hands what it has
        to the dataset it opens on."""
        session = {KEY: {("p1", "t1"): dict(STAR)}}
        annotations_mod.activate_dataset(session, "A")
        assert _live(session) == {("p1", "t1"): STAR}
        annotations_mod.activate_dataset(session, "B")
        assert _live(session) == {}

    def test_forget_drops_a_dataset_whether_or_not_it_is_selected(self):
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        annotations_mod.activate_dataset(session, "B")
        session[KEY][("p1", "t1")] = dict(NOTE)
        annotations_mod.forget_dataset(session, "A")
        assert "A" not in annotations_mod.dataset_records(session)
        annotations_mod.forget_dataset(session, "B")
        assert _live(session) == {}
        assert annotations_mod.dataset_records(session) == {}
        # Nothing of either comes back when a dataset of that name is opened.
        annotations_mod.activate_dataset(session, "A")
        assert _live(session) == {}

    def test_rename_keeps_the_annotations(self):
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        annotations_mod.activate_dataset(session, "B")
        annotations_mod.rename_dataset(session, "A", "A2")
        annotations_mod.rename_dataset(session, "B", "B2")
        assert session[annotations_mod.OWNER_KEY] == "B2"
        annotations_mod.activate_dataset(session, "A2")
        assert _live(session) == {("p1", "t1"): STAR}

    def test_the_wizards_dataset_starts_empty_and_is_adopted_by_its_name(self):
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        annotations_mod.begin_pending_dataset(session)
        annotations_mod.activate_dataset(session, annotations_mod.PENDING_DATASET)
        assert _live(session) == {}
        annotations_mod.adopt_pending_dataset(session, "New")
        assert session[annotations_mod.OWNER_KEY] == "New"
        assert not annotations_mod.activate_dataset(session, "New")
        annotations_mod.activate_dataset(session, "A")
        assert _live(session) == {("p1", "t1"): STAR}

    def test_adopt_pending_never_relabels_another_datasets_store(self):
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        annotations_mod.adopt_pending_dataset(session, "New")
        assert session[annotations_mod.OWNER_KEY] == "A"

    def test_pending_token_matches_metadata(self):
        from scanpath_studio import metadata

        assert annotations_mod.PENDING_DATASET == metadata.PENDING_DATASET

    def test_store_for_reads_a_dataset_that_is_not_selected(self):
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        annotations_mod.activate_dataset(session, "B")
        assert annotations_mod.store_for(session, "A") == {("p1", "t1"): STAR}
        assert annotations_mod.store_for(session, "B") == {}
        assert annotations_mod.store_for(session, "never opened") == {}

    def test_compare_b_reads_its_own_datasets_store(self, monkeypatch):
        """Compare's B filters (the ``cmp`` prefix) narrow by B's dataset."""

        from scanpath_studio.session_keys import COMPARE_SOURCE_STATE_KEY

        session: dict = {}
        annotations_mod.activate_dataset(session, "B")
        session[KEY][("p1", "t1")] = {"star": False, "tags": ["B tag"], "note": ""}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        monkeypatch.setattr(annotations_mod, "_session", lambda: session)

        session[COMPARE_SOURCE_STATE_KEY] = "B"
        assert "B tag" in annotations_mod.known_tags("cmp")
        assert "A tag" not in annotations_mod.known_tags("cmp")
        assert annotations_mod.filter_keys([("p1", "t1")], favorites_only=True) == [
            ("p1", "t1")
        ]
        assert (
            annotations_mod.filter_keys(
                [("p1", "t1")], favorites_only=True, prefix="cmp"
            )
            == []
        )
        from scanpath_studio.session_keys import SAME_DATASET

        session[COMPARE_SOURCE_STATE_KEY] = SAME_DATASET
        assert "A tag" in annotations_mod.known_tags("cmp")

    def test_compare_constants_match_their_owners(self):
        """Not imported (both owners import the store), so pinned here."""
        from scanpath_studio import data_source, dataset_store, tabs

        assert dataset_store.COMPARE_SAME_DATASET == data_source.THIS_DATASET
        assert dataset_store.COMPARE_PREFIX == tabs._COMPARE_FILTER_PREFIX

    def test_rename_refuses_to_overwrite_another_datasets_store(self):
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        annotations_mod.activate_dataset(session, "B")
        session[KEY][("p1", "t1")] = dict(NOTE)
        annotations_mod.activate_dataset(session, "C")
        assert not annotations_mod.rename_dataset(session, "A", "B")
        assert annotations_mod.store_for(session, "A") == {("p1", "t1"): STAR}
        assert annotations_mod.store_for(session, "B") == {("p1", "t1"): NOTE}
        # Nor onto the selected dataset's name.
        assert not annotations_mod.rename_dataset(session, "A", "C")
        assert annotations_mod.dataset_names(session) == {"A", "B", "C"}

    def test_a_new_dataset_starts_clean_under_a_stale_name(self):
        """A store left under the name the wizard's dataset takes is dropped,
        not merged into the new dataset."""
        session: dict = {
            annotations_mod.DATASET_STORE_KEY: {"New": {("p1", "t1"): dict(STAR)}}
        }
        annotations_mod.activate_dataset(session, annotations_mod.PENDING_DATASET)
        annotations_mod.adopt_pending_dataset(session, "New")
        assert session[annotations_mod.OWNER_KEY] == "New"
        assert _live(session) == {}
        assert "New" not in annotations_mod.dataset_records(session)

    def test_a_note_typed_before_a_switch_is_saved_by_its_callback(self, monkeypatch):
        """The editor's fields save on change: the switch's `activate_dataset`
        drops their widget state before any editor renders again."""
        from types import SimpleNamespace

        session: dict = {}
        fake_st = SimpleNamespace(session_state=session)
        monkeypatch.setattr(annotations_mod, "_session", lambda: session)
        monkeypatch.setattr(annotations_ui, "st", fake_st)
        annotations_mod.activate_dataset(session, "A")
        keys = ("annotrial_star_s", "annotrial_tags_s", "annotrial_note_s")
        session.update({keys[0]: False, keys[1]: ["Review"], keys[2]: "Typed."})
        annotations_ui._save_entry_callback(("p1", "t1", None), keys)
        session["annotrial_newtag_s"] = "Mine"
        annotations_ui._add_tag_callback(
            keys[1], "annotrial_newtag_s", (("p1", "t1", None), keys)
        )
        annotations_mod.activate_dataset(session, "B")
        assert annotations_mod.store_for(session, "A") == {
            ("p1", "t1"): {"star": False, "tags": ["Mine", "Review"], "note": "Typed."}
        }
        assert not [k for k in session if str(k).startswith("annotrial_")]


class TestCachePayload:
    """What the recovery cache writes and reads back (``persistence``)."""

    def _two_datasets(self) -> dict:
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p1", "t1")] = dict(STAR)
        annotations_mod.activate_dataset(session, "B")
        session[KEY][("p1", "t1")] = dict(NOTE)
        return session

    def test_round_trip_keeps_each_datasets_own(self):
        payload = annotations_mod.cache_payload(self._two_datasets())
        assert set(payload["datasets"]) == {"A", "B"}
        assert "unassigned" not in payload
        restored: dict = {}
        assert annotations_mod.restore_payload(restored, payload) == 2
        assert annotations_mod.payload_count(payload) == 2
        annotations_mod.activate_dataset(restored, "B")
        assert _live(restored) == {("p1", "t1"): NOTE}
        annotations_mod.activate_dataset(restored, "A")
        assert _live(restored) == {("p1", "t1"): STAR}

    def test_the_wizards_dataset_is_never_cached(self):
        session = self._two_datasets()
        annotations_mod.activate_dataset(session, annotations_mod.PENDING_DATASET)
        session[KEY][("p1", "t1")] = dict(STAR)
        assert set(annotations_mod.dataset_records(session)) == {"A", "B"}

    def test_unassigned_entries_are_adopted_by_the_dataset_opened_first(self):
        """Entries saved while no dataset owned the store name no dataset."""
        orphans = {
            "datasets": {},
            "unassigned": [
                {"participant_id": "p1", "trial_id": "t1", "star": True},
                "not a record",
            ],
        }
        assert annotations_mod.payload_count(orphans) == 2
        session: dict = {}
        assert annotations_mod.restore_payload(session, orphans) == 1
        # Before any dataset opens, a save keeps them unassigned — not lost.
        assert annotations_mod.cache_payload(session)["unassigned"]
        annotations_mod.activate_dataset(session, "The one it had selected")
        payload = annotations_mod.cache_payload(session)
        assert payload == {
            "datasets": {
                "The one it had selected": [
                    {
                        "participant_id": "p1",
                        "trial_id": "t1",
                        "star": True,
                        "tags": [],
                        "note": "",
                    }
                ]
            }
        }

    def test_the_add_wizard_never_adopts_unassigned_entries(self):
        """A session that opens on the add wizard (a `?source=upload` link)
        must not take a cache's unassigned entries into its uncached store —
        the first save would then write none of them."""
        orphans = [{"participant_id": "p1", "trial_id": "t1", "star": True}]
        session: dict = {}
        annotations_mod.restore_payload(session, {"unassigned": orphans})
        annotations_mod.activate_dataset(session, annotations_mod.PENDING_DATASET)
        assert _live(session) == {}
        assert annotations_mod.cache_payload(session)["unassigned"] == [
            {
                "participant_id": "p1",
                "trial_id": "t1",
                "star": True,
                "tags": [],
                "note": "",
            }
        ]
        annotations_mod.activate_dataset(session, "Bundled demo")
        assert set(_live(session)) == {("p1", "t1")}
        assert "unassigned" not in annotations_mod.cache_payload(session)

    @staticmethod
    def _restored_with_upload() -> dict:
        """A cache with an unassigned star restored beside upload ``U``, whose
        trials do not include it — so it is the demo's (or a corpus')."""
        import pandas as pd

        session: dict = {
            "_datasets": {
                "U": {
                    "fixations": pd.DataFrame(
                        {"participant_id": ["p2"], "trial_id": ["t2"]}
                    ),
                    "words": pd.DataFrame(),
                }
            }
        }
        orphans = [{"participant_id": "p1", "trial_id": "t1", "star": True}]
        annotations_mod.restore_payload(session, {"unassigned": orphans})
        return session

    def test_an_upload_opened_first_does_not_swallow_unassigned_entries(self):
        """Every restored upload was asked in the claim pass; one opened first
        must not take the entries it said no to."""
        session = self._restored_with_upload()
        annotations_mod.activate_dataset(session, "U")
        assert _live(session) == {}
        assert annotations_mod.cache_payload(session)["unassigned"]
        annotations_mod.activate_dataset(session, "Bundled demo")
        assert set(_live(session)) == {("p1", "t1")}
        assert annotations_mod.store_for(session, "U") == {}

    def test_after_the_add_wizard_the_new_upload_does_not_take_them(self):
        """A `?source=upload` first run, then ✅ Add dataset: the new upload is
        an upload too, so the entries wait for the first built-in or corpus."""
        session = self._restored_with_upload()
        annotations_mod.activate_dataset(session, annotations_mod.PENDING_DATASET)
        session["_datasets"]["New"] = session["_datasets"]["U"]
        annotations_mod.adopt_pending_dataset(session, "New")
        assert not annotations_mod.activate_dataset(session, "New")
        assert _live(session) == {}
        annotations_mod.activate_dataset(session, "Bundled demo")
        assert set(_live(session)) == {("p1", "t1")}

    def test_adoption_can_wait_for_the_load(self):
        """`app.main` activates with ``adopt=False`` and adopts once the load
        says which dataset is shown."""
        session = self._restored_with_upload()
        annotations_mod.activate_dataset(session, "Some corpus", adopt=False)
        assert _live(session) == {}
        assert annotations_mod.adopt_unassigned(session) == 1
        assert set(_live(session)) == {("p1", "t1")}
        assert annotations_mod.adopt_unassigned(session) == 0

    def test_an_unassigned_entry_goes_to_the_uploads_whose_trials_have_it(self):
        """Unassigned entries go by trial membership: to every upload that has
        the trial, and only the unclaimed rest to the first dataset opened."""
        import pandas as pd

        def upload(*pairs, trial_column="trial_id"):
            return {
                "fixations": pd.DataFrame(
                    {
                        "participant_id": [p for p, _ in pairs],
                        trial_column: [t for _, t in pairs],
                    }
                ),
                "words": pd.DataFrame(),
            }

        note = {"star": False, "tags": [], "note": "n"}
        orphans = [
            {"participant_id": "p1", "trial_id": "t1", **note},
            {"participant_id": "p1", "trial_id": "t1", "screen_id": "s2", **note},
            {"participant_id": "p2", "trial_id": "t2", **note},
            {"participant_id": "p3", "trial_id": "shared", **note},
            {"participant_id": "p9", "trial_id": "t9", **note},
        ]
        session: dict = {
            "_datasets": {
                "U1": upload(("p1", "t1"), ("p3", "shared")),
                "U2": upload(
                    ("p2", "t2"), ("p3", "shared"), trial_column="unique_trial_id"
                ),
            }
        }
        assert annotations_mod.restore_payload(session, {"unassigned": orphans}) == 5
        assert set(annotations_mod.store_for(session, "U1")) == {
            ("p1", "t1"),
            ("p1", "t1", "s2"),
            ("p3", "shared"),
        }
        assert set(annotations_mod.store_for(session, "U2")) == {
            ("p2", "t2"),
            ("p3", "shared"),
        }
        annotations_mod.activate_dataset(session, "Bundled demo")
        assert set(_live(session)) == {("p9", "t9")}
        assert set(annotations_mod.dataset_records(session)) == {
            "Bundled demo",
            "U1",
            "U2",
        }

    def test_the_cache_signature_skips_stored_stores_but_sees_every_change(self):
        session = self._two_datasets()  # B selected, A in the store
        before = annotations_mod.store_signature(session)
        assert not annotations_mod.activate_dataset(session, "B")
        assert annotations_mod.store_signature(session) == before
        # The stored store is not serialized — only its revision is there.
        assert NOTE["note"] in str(before) and STAR["note"] not in str(before)
        session[KEY][("p2", "t2")] = dict(STAR)  # an edit to the live store
        edited = annotations_mod.store_signature(session)
        assert edited != before
        for change in (
            lambda s: annotations_mod.activate_dataset(s, "A"),
            lambda s: annotations_mod.rename_dataset(s, "B", "B2"),
            lambda s: annotations_mod.forget_dataset(s, "B2"),
            lambda s: annotations_mod.restore_payload(s, {"datasets": {}}),
        ):
            last = annotations_mod.store_signature(session)
            change(session)
            assert annotations_mod.store_signature(session) != last

    def test_a_dataset_this_session_already_holds_keeps_its_own(self):
        session = self._two_datasets()  # B selected, A in the store
        other = {
            "datasets": {"A": [{"participant_id": "x", "trial_id": "y", "star": True}]}
        }
        assert annotations_mod.restore_payload(session, other) == 0
        assert annotations_mod.store_for(session, "A") == {("p1", "t1"): STAR}

    def test_malformed_payloads_restore_nothing(self):
        flat = [{"participant_id": "p1", "trial_id": "t1", "star": True}]
        for payload in (
            None,
            5,
            "x",
            flat,
            {"datasets": [1]},
            {"datasets": {"A": "x"}},
        ):
            session: dict = {}
            assert annotations_mod.restore_payload(session, payload) == 0
            assert session[KEY] == {}


class TestAnnotationsFile:
    """🗂️ Data → Annotations' JSON file, schema 3."""

    def test_the_file_names_its_dataset_and_imports_without_it(self):
        store = {("p1", "t1"): dict(STAR)}
        text = serialize(store, dataset="Pilot")
        assert json.loads(text)["schema"] == annotations_mod.SCHEMA_VERSION == 4
        assert annotations_mod.file_dataset(text) == "Pilot"
        assert deserialize(text) == store

    def test_an_old_file_names_no_dataset_and_still_imports(self):
        old = json.dumps(
            {
                "schema": 2,
                "annotations": [
                    {"participant_id": "p1", "trial_id": "t1", "star": True}
                ],
            }
        )
        assert annotations_mod.file_dataset(old) is None
        store: dict = {}
        applied, skipped = annotations_mod.merge_records(
            store, store_to_records(deserialize(old)), {("p1", "t1")}
        )
        assert (applied, skipped) == (1, 0)
        assert annotations_mod.file_dataset("not json") is None

    @pytest.mark.parametrize(
        "document",
        [
            {"annotations": [1]},
            {"annotations": None},
            {"annotations": "x"},
            {"something": "else"},
            5,
            [{"participant_id": "p", "trial_id": "t", "tags": 3}],
            [{"participant_id": "p", "trial_id": "t", "tags": [{"a": 1}]}],
            [{"participant_id": "p", "trial_id": "t", "star": "yes"}],
            [{"participant_id": "p", "trial_id": "t", "note": ["n"]}],
            [{"participant_id": {"id": 1}, "trial_id": "t", "star": True}],
            [{"trial_id": "t", "star": True}],
        ],
    )
    def test_a_wrongly_shaped_file_is_refused_not_half_read(self, document):
        with pytest.raises(annotations_mod.AnnotationsFileError):
            deserialize(json.dumps(document))

    def test_an_empty_annotations_list_is_a_valid_file(self):
        assert deserialize(json.dumps({"schema": 3, "annotations": []})) == {}


def _bad_import_app():
    import streamlit as st

    import scanpath_studio.annotations as ann
    import scanpath_studio.annotations_ui as ann_ui

    class _Upload:
        def getvalue(self) -> bytes:
            return st.session_state["_bytes"]

    st.session_state.setdefault(
        ann.ANNOTATIONS_STATE_KEY,
        {("p", "t"): {"star": True, "tags": ["keep"], "note": ""}},
    )
    st.session_state["_upload"] = _Upload()
    ann_ui._import_dataset_annotations("_upload", frozenset({("p", "t")}), "test")


def _review_import_app():
    import io

    import streamlit as st

    import scanpath_studio.annotations as ann
    import scanpath_studio.annotations_ui as ann_ui

    trials = frozenset({("01", "trial"), ("01", "new")})
    ann.activate_dataset(st.session_state, "uploaded-id")
    if "_initialized" not in st.session_state:
        ann.set_entry(
            "01", "trial", screen_id="page1", star=False, tags=[], note="Original"
        )
        st.session_state["uploaded"] = io.BytesIO(st.session_state["_incoming"])
        ann_ui._import_dataset_annotations("uploaded", trials, "Pilot")
        st.session_state["_initialized"] = True
    if st.button("Choose another file"):
        st.session_state["uploaded"] = io.BytesIO(st.session_state["_incoming"])
        ann_ui._import_dataset_annotations("uploaded", trials, "Pilot")
    ann_ui._review_import("Pilot", trials)
    ann_ui.render_disputed_note(st, "01", "trial", "page1")


def test_newer_file_shows_a_notice_before_applying_known_fields():
    from streamlit.testing.v1 import AppTest

    entry = {"participant_id": "01", "trial_id": "new", "note": "Check", "future": 7}
    at = AppTest.from_function(_review_import_app)
    at.session_state["_incoming"] = json.dumps(
        {"schema": annotations_mod.SCHEMA_VERSION + 1, "annotations": [entry]}
    ).encode()
    at.run()
    assert not at.exception
    assert any("newer format" in warning.value for warning in at.warning)
    assert ("01", "new") not in at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY]
    next(b for b in at.button if b.label == "Apply import").click().run()
    assert (
        at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY][("01", "new")]["note"]
        == "Check"
    )
    assert not at.warning


def test_review_conflicting_import_preserves_local_note_until_explicit_acceptance():
    from streamlit.testing.v1 import AppTest

    key = ("01", "trial", "page1")
    incoming = {
        key: dict(star=True, tags=["review"], note="Incoming"),
        ("01", "new"): dict(star=True, tags=[], note="Added"),
    }
    at = AppTest.from_function(_review_import_app)
    at.session_state["_incoming"] = serialize(
        incoming, dataset="Coauthor's pilot"
    ).encode()
    at.run()
    assert not at.exception
    assert (
        at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY][key]["note"]
        == "Original"
    )
    next(b for b in at.button if b.label == "Open disputed reading").click().run()
    assert at.table[0].value["note"].tolist() == ["Original", "Incoming"]
    at.checkbox[0].check().run()
    incoming[key]["note"] = "Second file"
    at.session_state["_incoming"] = serialize(incoming).encode()
    next(b for b in at.button if b.label == "Choose another file").click().run()
    assert not at.checkbox[0].value
    next(b for b in at.button if b.label == "Apply import").click().run()
    assert not at.exception
    assert (
        at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY][key]["note"]
        == "Original"
    )
    assert (
        at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY][("01", "new")]["note"]
        == "Added"
    )


@pytest.mark.parametrize(
    "payload",
    [
        b'{"annotations":[1]}',
        b'{"annotations":[{"participant_id":"p","trial_id":"t","tags":3}]}',
        b"not json",
    ],
)
def test_importing_a_malformed_file_reports_it_and_keeps_the_store(payload):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_bad_import_app)
    at.session_state["_bytes"] = payload
    at.run()
    assert not at.exception, at.exception
    note = at.session_state["_dataset_annotations_note"]
    assert note.startswith("error:That file is not an annotations JSON file")
    assert at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY] == {
        ("p", "t"): {"star": True, "tags": ["keep"], "note": ""}
    }


def _parent_screen_app():
    import scanpath_studio.annotations_ui as ann_ui

    ann_ui.render_trial_annotations("p", "t", screen_id="parent", bare=True)


def _colliding_ids_app():
    import streamlit as st

    import scanpath_studio.annotations_ui as ann_ui

    pick = st.selectbox("Reading", ["one", "two"])
    ann_ui.render_trial_annotations(
        *(("a__b", "c") if pick == "one" else ("a", "b__c"))
    )


class TestEditorKeysAreTheStoreKeys:
    """Joining the ids with ``__`` and writing the parent scope as ``parent``
    would let two distinct store keys share widgets — and opening the second
    would copy the first's star into it."""

    def test_a_screen_named_parent_is_not_its_trials_parent(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_parent_screen_app).run()
        at.checkbox[0].check().run()
        at.radio[0].set_value("This screen").run()
        assert not at.exception, at.exception
        assert "star this screen" in at.checkbox[0].label
        assert "this screen" in at.text_area[0].placeholder
        records = annotations_mod.store_to_records(
            at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY]
        )
        assert [(r["trial_id"], r.get("screen_id")) for r in records] == [("t", None)]

    def test_ids_that_join_alike_keep_their_own_annotations(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_colliding_ids_app).run()
        at.checkbox[0].check().run()
        at.selectbox[0].set_value("two").run()
        assert not at.exception, at.exception
        assert at.checkbox[0].value is False
        records = annotations_mod.store_to_records(
            at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY]
        )
        assert [(r["participant_id"], r["trial_id"]) for r in records] == [
            ("a__b", "c")
        ]

    def test_the_slug_keeps_every_id_whole(self):
        slug = annotations_ui.widget_slug
        assert slug("a__b", "c") != slug("a", "b__c")
        assert slug("p", "t") != slug("p", "t", "parent")


def _two_readings_app():
    import streamlit as st

    import scanpath_studio.annotations as ann
    import scanpath_studio.annotations_ui as ann_ui

    ann.activate_dataset(st.session_state, "Pilot")
    pick = st.selectbox("Reading", ["one", "two"])
    ann_ui.render_trial_annotations("P1", "T1" if pick == "one" else "T2", bare=True)


class TestTheEditReceipt:
    """ "Updated in this session" confirms an edit in the editor of the reading
    it was made on, and goes once another reading is open."""

    @staticmethod
    def _receipts(at) -> list[str]:
        return [
            str(el.proto.body)
            for el in at.get("html")
            if "Updated in this session" in str(el.proto.body)
        ]

    def test_it_is_said_for_its_own_reading_only(self):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_two_readings_app).run()
        assert self._receipts(at) == []
        at.checkbox[0].check().run()
        assert not at.exception, at.exception
        (receipt,) = self._receipts(at)
        assert "P1 / T1 (whole trial)" in receipt

        at.selectbox[0].set_value("two").run()
        assert self._receipts(at) == []
        at.selectbox[0].set_value("one").run()
        assert self._receipts(at) == [], "the receipt was for the earlier visit"

    def test_a_dataset_switch_drops_it(self):
        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[annotations_mod.RECEIPT_KEY] = ("A", ("P1", "T1", None), "done")
        annotations_mod.activate_dataset(session, "B")
        assert annotations_mod.RECEIPT_KEY not in session


class TestTrialFiltersAreTrialLevel:
    """The trial filters read the trial's own annotation; a screen's star or
    tag neither keeps nor drops its trial, so the pickers do not offer a tag
    used only on screens, and the panel says where screen annotations are."""

    def _session(self, monkeypatch) -> dict:

        session: dict = {}
        annotations_mod.activate_dataset(session, "A")
        session[KEY][("p", "t", "s1")] = {
            "star": True,
            "tags": ["screen only"],
            "note": "",
        }
        session[KEY][("p", "u")] = {"star": False, "tags": ["trial tag"], "note": ""}
        monkeypatch.setattr(annotations_mod, "_session", lambda: session)
        return session

    def test_the_picker_offers_trial_level_tags_only(self, monkeypatch):
        self._session(monkeypatch)
        trial_tags = annotations_mod.known_tags(trial_level=True)
        assert "trial tag" in trial_tags
        assert "screen only" not in trial_tags
        # The per-trial editor still suggests every tag in use.
        assert "screen only" in annotations_mod.known_tags()

    def test_a_screen_annotation_does_not_select_its_trial(self, monkeypatch):
        self._session(monkeypatch)
        keys = [("p", "t"), ("p", "u")]
        assert annotations_mod.filter_keys(keys, favorites_only=True) == []
        assert annotations_mod.filter_keys(keys, excluded_tags=["screen only"]) == keys

    def test_screen_annotations_are_detected_for_the_note(self, monkeypatch):
        session = self._session(monkeypatch)
        assert annotations_mod.has_screen_annotations()
        del session[KEY][("p", "t", "s1")]
        assert not annotations_mod.has_screen_annotations()


def _open_row_app():
    """Click row ``_row`` of the Annotations table's **Open** column."""
    import streamlit as st

    import scanpath_studio.annotations_ui as ann_ui

    records = [
        {"participant_id": "p", "trial_id": "t", "screen_id": "s2"},
        {"participant_id": "p", "trial_id": "hidden"},
        {"participant_id": "p", "trial_id": "gone"},
    ]
    st.session_state["_click"] = {"row": st.session_state["_row"]}
    ann_ui._open_annotation(
        "_click",
        records,
        frozenset({("p", "t"), ("p", "hidden")}),
        frozenset({("p", "t")}),
    )


class TestOpenAnAnnotatedReading:
    """Data Management → Annotations: a row's **Open** shows its reading."""

    def _click(self, row: int):
        from streamlit.testing.v1 import AppTest

        at = AppTest.from_function(_open_row_app)
        at.session_state["_row"] = row
        at.run()
        assert not at.exception, at.exception
        return at.session_state

    def test_a_screen_annotation_opens_its_trial_and_screen(self):
        from scanpath_studio.url_state import PENDING_TRIAL_KEY

        state = self._click(0)
        assert state[PENDING_TRIAL_KEY] == {
            "participant_id": "p",
            "trial_id": "t",
            "screen_id": "s2",
        }
        assert state["main_nav"] == "Scanpath Visualization"

    def test_a_trial_the_filters_hide_is_explained_not_opened(self):
        from scanpath_studio.url_state import PENDING_TRIAL_KEY

        state = self._click(1)
        assert PENDING_TRIAL_KEY not in state
        assert "main_nav" not in state
        assert "the trial filters hide it" in state["_dataset_annotations_note"]

    def test_a_trial_the_dataset_has_not_loaded_is_explained(self):
        from scanpath_studio.url_state import PENDING_TRIAL_KEY

        state = self._click(2)
        assert PENDING_TRIAL_KEY not in state
        assert "hasn't loaded that trial" in state["_dataset_annotations_note"]


class TestFlaggedFixations:
    """Fixations flagged for review, from the figure's right-click menu."""

    def test_a_file_keeps_its_flags_and_an_older_file_reads_without_them(self):
        store = {("p1", "t1"): {**STAR, "flags": ["12", "3"]}}
        back = deserialize(serialize(store))
        # Ids in number order, not text order.
        assert back == {("p1", "t1"): {**STAR, "flags": ["3", "12"]}}
        assert (
            "flags"
            not in deserialize(serialize({("p1", "t1"): dict(STAR)}))[("p1", "t1")]
        )

    def test_a_file_with_flags_that_are_not_ids_is_refused(self):
        bad = {
            "annotations": [
                {
                    "participant_id": "p",
                    "trial_id": "t",
                    annotations_mod.FLAGS_FIELD: "3",
                }
            ]
        }
        with pytest.raises(annotations_mod.AnnotationsFileError):
            deserialize(json.dumps(bad))

    def test_toggling_flags_then_clears_and_drops_an_empty_entry(self, monkeypatch):
        store: dict = {}
        monkeypatch.setattr(annotations_mod, "live_store", lambda: store)
        assert annotations_mod.toggle_flag("p", "t", 7.0) is True
        assert store == {
            ("p", "t"): {"star": False, "tags": [], "note": "", "flags": ["7"]}
        }
        # A tag or note edit in the editor leaves the flags alone.
        annotations_mod.set_entry("p", "t", star=True, tags=[], note="")
        assert store[("p", "t")]["flags"] == ["7"]
        assert annotations_mod.toggle_flag("p", "t", "7") is False
        assert store == {("p", "t"): {"star": True, "tags": [], "note": ""}}
        annotations_mod.set_entry("p", "t", star=False, tags=[], note="")
        assert store == {}

    def test_a_flag_on_a_screen_counts_for_its_trial(self, monkeypatch):
        store = {
            ("p", "t", "s2"): {"star": False, "tags": [], "note": "", "flags": ["4"]}
        }
        monkeypatch.setattr(annotations_mod, "live_store", lambda: store)
        assert annotations_mod.flagged_fixations("p", "t") == ["4"]
        assert annotations_mod.toggle_flag("p", "t", "4") is False
        assert store == {}

    def test_flag_counts_count_each_fixation_once_per_trial(self, monkeypatch):
        entry = {"star": False, "tags": [], "note": ""}
        store = {
            ("p", "t"): {**entry, "flags": ["1", "2"]},
            ("p", "t", "s2"): {**entry, "flags": ["2", "9"]},
            ("q", "t"): {**entry, "star": True},
        }
        monkeypatch.setattr(annotations_mod, "live_store", lambda: store)
        assert annotations_mod.flag_counts() == {("p", "t"): 3}

    def test_a_table_gives_flags_as_text_or_lists_and_merges_them(self):
        frame = pd.DataFrame(
            {
                "participant_id": ["p", "p"],
                "trial_id": ["t", "t"],
                annotations_mod.FLAGS_FIELD: ["3; 12", ["5"]],
            }
        )
        given = annotations_mod.frame_entries(frame)
        assert given == {("p", "t"): {"tags": [], "flags": ["3", "5", "12"]}}
        old = {("p", "t"): {"star": True, "tags": [], "note": "", "flags": ["1"]}}
        merged = annotations_mod.apply_entries(old, given)
        assert merged[("p", "t")]["flags"] == ["1", "3", "5", "12"]

    def test_the_table_has_a_flags_column_only_once_a_fixation_is_flagged(self):
        plain = annotations_mod.store_to_frame({("p", "t"): dict(STAR)})
        assert annotations_mod.FLAGS_FIELD not in plain.columns
        flagged = annotations_mod.store_to_frame({("p", "t"): {**STAR, "flags": ["2"]}})
        assert flagged[annotations_mod.FLAGS_FIELD].tolist() == [["2"]]


def test_a_script_may_give_one_fixation_id_per_cell():
    """A numeric ``flagged_for_review`` column (one fixation per row) reads as
    one flag each, as text or a list would."""
    frame = pd.DataFrame(
        {
            "participant_id": ["p1", "p2", "p3"],
            "trial_id": ["t1", "t1", "t1"],
            annotations_mod.FLAGS_FIELD: [3, 5.0, None],
        }
    )
    entries = annotations_mod.frame_entries(frame)
    flags = {key: entry.get("flags", []) for key, entry in entries.items()}
    assert flags[("p1", "t1")] == ["3"]
    assert flags[("p2", "t1")] == ["5"]
    assert flags.get(("p3", "t1"), []) == []
