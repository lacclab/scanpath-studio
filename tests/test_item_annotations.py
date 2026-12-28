"""Annotations on single fixations and words: a flag and tags.

The pure layer (`item_annotations`), a file or table of them read back
(`annotations`), the dialog that edits them, the Data page that lists them,
the script and command-line access, and the Export bundle's columns.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pandas as pd
import pytest

import scanpath_studio.api as sps
import scanpath_studio.dataio.annotations as ann
from scanpath_studio import cli
from scanpath_studio.dataio import persistence
from scanpath_studio.dataio.item_annotations import (
    FIXATIONS,
    FLAGGED_COLUMN,
    TAGS_COLUMN,
    WORDS,
    Change,
    Item,
    change_items,
    item_table,
    mark_for,
    marks_on,
    readings_of_words,
    row_items,
    with_annotation_columns,
)

FLAG = Change(flagged=True)


def _words() -> pd.DataFrame:
    """Two readers of one text over two screens, whose word ids restart."""
    rows = [
        (p, f"{p}_t1", "A", screen, i, text)
        for p in ("p1", "p2")
        for screen, line in (("s1", "The cat sat"), ("s2", "The dog ran"))
        for i, text in enumerate(line.split(), start=1)
    ]
    columns = ["participant_id", "trial_id", "text_id", "screen_id", "word_id", "text"]
    boxes = {"x": 0.0, "y": 0.0, "width": 10.0, "height": 10.0}
    words = pd.DataFrame(rows, columns=columns).assign(**boxes)
    return words.assign(x=(words["word_id"] - 1) * 10.0)


def _fixations() -> pd.DataFrame:
    """Each screen fixated twice by each eye, whose fixation ids restart."""
    return pd.DataFrame(
        [
            (p, f"{p}_t1", screen, i, eye, 10.0 * i - 5, 5.0, 100.0 * i, 200.0 + i)
            for p in ("p1", "p2")
            for screen in ("s1", "s2")
            for i in (1, 2)
            for eye in ("L", "R")
        ],
        columns=[
            "participant_id",
            "trial_id",
            "screen_id",
            "fixation_id",
            "eye",
            "x",
            "y",
            "timestamp_ms",
            "duration_ms",
        ],
    )


S1, S2 = ("p1", "p1_t1", "s1"), ("p1", "p1_t1", "s2")


# ---------------------------------------------------------------------------
# One item
# ---------------------------------------------------------------------------


def test_a_flag_is_on_one_screen_and_one_eye_only():
    store: dict = {}
    change_items(store, FIXATIONS, S1, [Item("2", "L")], FLAG)
    marks = marks_on(store, FIXATIONS, S1)
    assert mark_for(FIXATIONS, marks, Item("2", "L")) is not None
    assert mark_for(FIXATIONS, marks, Item("2", "R")) is None
    # The next screen counts its fixations from 1 again.
    assert marks_on(store, FIXATIONS, S2) == []


def test_editing_items_together_keeps_what_differs_between_them():
    store: dict = {}
    change_items(store, WORDS, S1, [Item("1")], Change(flagged=True, add=("Name",)))
    both = [Item("1"), Item("2")]
    change_items(store, WORDS, S1, both, Change(add=("Rare",)))
    assert store[S1]["words"] == [
        {"word_id": "1", "flagged": True, "tags": ["Name", "Rare"]},
        {"word_id": "2", "flagged": False, "tags": ["Rare"]},
    ]
    change_items(store, WORDS, S1, both, Change(flagged=False, remove=("Rare",)))
    assert store[S1]["words"] == [{"word_id": "1", "flagged": False, "tags": ["Name"]}]
    change_items(store, WORDS, S1, both, Change(remove=("Name",)))
    assert store == {}


def _loose_store(**mark: object) -> dict:
    """A store whose one mark names no screen, nor (a fixation's) eye."""
    record = {"participant_id": "p1", "trial_id": "p1_t1", **mark}
    return ann.records_to_store([record])


def test_editing_one_item_a_loose_mark_is_on_leaves_the_others(monkeypatch):
    """A script may save a mark by the fixation number alone, which is on each
    screen and eye; opening the dataset puts it on each, so clearing one keeps
    the rest."""
    store = _loose_store(fixations=[{"fixation_id": 2, "flagged": True}])
    store |= {
        ("gone", "t"): _loose_store(words=[{"word_id": 1, "tags": ["a"]}])[
            ("p1", "p1_t1")
        ]
    }
    lost = dict(store["gone", "t"])
    session: dict = {ann.ANNOTATIONS_STATE_KEY: store}
    monkeypatch.setattr(ann, "_session", lambda: session)
    ann.settle_items(_words(), _fixations())
    assert ("p1", "p1_t1") not in store
    ann.annotate_items(FIXATIONS, S1, [Item("2", "L")], Change(flagged=False))
    left = {(k[2], m["eye"]) for k in (S1, S2) for m in store[k]["fixations"]}
    assert left == {("s1", "R"), ("s2", "L"), ("s2", "R")}
    # A mark on a trial the dataset has not loaded stays as it was given.
    assert store["gone", "t"] == lost


def test_all_readers_of_a_text_are_found_by_screen_and_word():
    words = _words()
    found = readings_of_words(words, S2, [Item("2")])
    assert found == {("p2", "p2_t1", "s2"): [Item("2")]}
    # Another wording at the same place is another word.
    words.loc[words["participant_id"].eq("p2") & words["text"].eq("dog"), "text"] = (
        "fox"
    )
    assert readings_of_words(words, S2, [Item("2")]) == {}


# ---------------------------------------------------------------------------
# Tables and files
# ---------------------------------------------------------------------------


def test_the_fixations_table_says_where_and_when_each_one_was():
    store: dict = {}
    tagged = Change(flagged=True, add=("Blink",))
    change_items(store, FIXATIONS, S2, [Item("2", "L")], tagged)
    table = item_table(store, FIXATIONS, words=_words(), fixations=_fixations())
    row = table.iloc[0]
    assert len(table) == 1
    assert (row["screen_id"], row["fixation_id"], row["eye"]) == ("s2", "2", "L")
    assert (row["x"], row["timestamp_ms"], row["duration_ms"]) == (15.0, 200.0, 202.0)
    assert (row["word_id"], row["text"]) == ("2", "dog")
    assert (row["flagged"], row["tags"]) == (True, ["Blink"])


def test_a_mark_on_an_item_the_data_lacks_keeps_its_row():
    store: dict = {}
    change_items(store, WORDS, S1, [Item("99"), Item("2")], FLAG)
    table = item_table(store, WORDS, words=_words())
    assert table["word_id"].tolist() == ["2", "99"]
    assert table["text"].tolist()[0] == "cat"
    assert pd.isna(table["text"].tolist()[1])


@pytest.mark.parametrize("kind", [FIXATIONS, WORDS])
def test_a_table_written_as_csv_reads_back(kind):
    store: dict = {}
    item = Item("2", "R") if kind == FIXATIONS else Item("2")
    change_items(store, kind, S1, [item], Change(flagged=True, add=("a", "b c")))
    table = item_table(store, kind, words=_words(), fixations=_fixations())
    text = io.BytesIO(ann.frame_csv(table).encode())
    assert ann.apply_entries({}, ann.frame_entries(ann.read_csv(text))) == store


@pytest.mark.parametrize(
    ("columns", "message"),
    [
        ({"word_id": [1]}, "no flagged or tags column"),
        ({"word_id": [None], "flagged": [True]}, "no word_id"),
        ({"word_id": [1], "flagged": ["maybe"]}, "flagged"),
        ({"word_id": [1], "flagged": [True], "note": ["n"]}, "not a note"),
        ({"fixation_id": [1, 1], "flagged": [True, False]}, "another flagged"),
    ],
)
def test_a_table_that_cannot_annotate_items_says_why(columns, message):
    frame = pd.DataFrame(columns).assign(participant_id="p", trial_id="t")
    with pytest.raises(ann.AnnotationsFileError, match=message):
        ann.frame_entries(frame)


@pytest.mark.parametrize(
    "bad",
    [
        {"fixations": "3"},
        {"fixations": [3]},
        {"fixations": [{"flagged": True}]},
        {"fixations": [{"fixation_id": 3, "flagged": "yes"}]},
        {"words": [{"word_id": 3, "tags": "a"}]},
    ],
)
def test_a_file_with_malformed_items_is_refused(bad):
    record = {"participant_id": "p", "trial_id": "t", **bad}
    with pytest.raises(ann.AnnotationsFileError):
        ann.deserialize(json.dumps({"annotations": [record]}))


def test_an_import_puts_each_mark_on_the_items_it_names():
    """A row without a screen or eye is on every fixation with that number; one
    on none is left out and counted."""
    given = pd.DataFrame(
        {
            "participant_id": "p1",
            "trial_id": "p1_t1",
            "fixation_id": [1, 7],
            "flagged": True,
        }
    )
    store = ann.apply_entries({}, ann.frame_entries(given))
    units, skipped = ann.dataset_units(
        store, [("p1", "p1_t1")], words=_words(), fixations=_fixations()
    )
    assert skipped == 1
    assert {(u.key[2], u.item.eye) for u in units} == {
        ("s1", "L"),
        ("s1", "R"),
        ("s2", "L"),
        ("s2", "R"),
    }


@pytest.mark.parametrize("as_table", [True, False], ids=["table", "records"])
@pytest.mark.parametrize(
    ("given", "flagged", "tags"),
    [
        ({"tags": ["QC"]}, True, ["Mine", "QC"]),
        ({"flagged": False}, False, ["Mine"]),
    ],
    ids=["a tag alone", "a flag cleared"],
)
def test_a_merge_changes_only_what_is_stated(as_table, given, flagged, tags):
    """A table and a JSON record say the same thing the same way."""
    store: dict = {}
    change_items(store, WORDS, S1, [Item("2")], Change(flagged=True, add=("Mine",)))
    reading = dict(zip(("participant_id", "trial_id", "screen_id"), S1, strict=True))
    incoming = (
        ann.frame_entries(pd.DataFrame([{**reading, "word_id": 2, **given}]))
        if as_table
        else ann.record_entries([{**reading, "words": [{"word_id": 2, **given}]}])
    )
    known, left_out = ann.resolve_items(incoming, _words(), _fixations())
    assert left_out == []
    after = ann.apply_entries(store, known)
    assert after[S1]["words"] == [{"word_id": "2", "flagged": flagged, "tags": tags}]


def test_records_that_clear_different_flags_on_one_reading_disagree():
    reading = dict(zip(("participant_id", "trial_id", "screen_id"), S1, strict=True))
    records = [{**reading, "words": [{"word_id": i, "flagged": False}]} for i in (1, 2)]
    with pytest.raises(ann.AnnotationsFileError, match="disagree"):
        ann.record_entries(records)


def test_matching_marks_to_rows_reads_each_mark_once(monkeypatch):
    """The figure matches a reading's marks on every rerun, so its cost grows
    with the rows plus the marks, not with their product."""
    from scanpath_studio.dataio import item_annotations

    items = [Item(str(i), "L") for i in range(500)]
    store: dict = {}
    change_items(store, FIXATIONS, S1, items, FLAG)
    marks = store[S1]["fixations"]
    calls = []
    real = item_annotations.item_of
    monkeypatch.setattr(
        item_annotations, "item_of", lambda *a: calls.append(1) or real(*a)
    )
    assert all(item_annotations.marks_for(FIXATIONS, marks, items))
    assert len(calls) == len(marks)


def test_replacing_one_kind_leaves_the_others():
    store: dict = {}
    change_items(store, FIXATIONS, S1, [Item("1", "L")], FLAG)
    change_items(store, WORDS, S1, [Item("1")], FLAG)
    store[S1]["note"] = "Mine"
    given = {S1: {"words": [{"word_id": "2", "flagged": True, "tags": []}]}}
    after = ann.apply_entries(store, given, replace={WORDS})
    assert [m["word_id"] for m in after[S1]["words"]] == ["2"]
    assert after[S1]["fixations"] == store[S1]["fixations"]
    assert after[S1]["note"] == "Mine"


def test_exported_rows_say_what_is_annotated_on_them():
    store: dict = {}
    change_items(store, FIXATIONS, S1, [Item("1", "L")], FLAG)
    tags = Change(add=("a", "b"))
    change_items(store, FIXATIONS, S2, [Item("2", "R")], tags)
    frame = _fixations().query("participant_id == 'p1'").reset_index(drop=True)
    shown = with_annotation_columns(FIXATIONS, frame, store, ("p1", "p1_t1"))
    flagged = shown[shown[FLAGGED_COLUMN]]
    assert row_items(FIXATIONS, flagged) == [Item("1", "L")]
    assert flagged["screen_id"].tolist() == ["s1"]
    assert shown.loc[shown[TAGS_COLUMN].ne(""), TAGS_COLUMN].tolist() == ["a; b"]


# ---------------------------------------------------------------------------
# From a script and the command line
# ---------------------------------------------------------------------------


@pytest.fixture
def pages(tmp_path, monkeypatch) -> Path:
    """The tables above saved as a dataset, *Pages*, in a cache of its own."""
    root = tmp_path / "cache"
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    sps.add_dataset("Pages", _words(), _fixations())
    return root


def test_a_script_writes_and_reads_item_tables(pages):
    given = pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["p1_t1", "p1_t1"],
            "screen_id": ["s1", "s1"],
            "word_id": [2, 50],
            "tags": ["Rare", "Rare"],
        }
    )
    result = sps.write_annotations("Pages", given)
    assert result.unknown_items["word_id"].tolist() == ["50"]
    words = sps.read_annotations("Pages", "words")
    assert words[["word_id", "text"]].to_numpy().tolist() == [["2", "cat"]]
    assert sps.read_annotations("Pages").empty
    assert sps.read_annotations("Pages", "fixations").empty
    # Replacing the words table leaves the trials' own annotations.
    trial = {"participant_id": "p1", "trial_id": "p1_t1", "note": "Keep"}
    sps.write_annotations("Pages", [trial])
    sps.write_annotations("Pages", given.assign(word_id=[1, 3]), mode="replace")
    assert sps.read_annotations("Pages", "words")["word_id"].tolist() == ["1", "3"]
    assert sps.read_annotations("Pages")["note"].tolist() == ["Keep"]


def test_a_script_clears_a_flag_stored_without_its_screen(pages):
    """An older cache may hold a flag by the fixation number alone."""
    path = pages / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    old = {"participant_id": "p1", "trial_id": "p1_t1", "flagged_for_review": ["2"]}
    manifest["annotations"] = {"datasets": {"Pages": [old]}}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    table = sps.read_annotations("Pages", "fixations")
    assert len(table) == 4
    sps.write_annotations("Pages", table.iloc[:1].assign(flagged=False))
    assert len(sps.read_annotations("Pages", "fixations")) == 3


def test_the_command_line_exports_and_imports_a_table(pages, tmp_path, capsys):
    given = tmp_path / "flags.csv"
    given.write_text(
        "participant_id,trial_id,screen_id,fixation_id,eye,flagged\n"
        "p1,p1_t1,s2,1,L,true\np1,p1_t1,s2,9,L,true\n",
        encoding="utf-8",
    )
    cli.main(["annotations", "import", "Pages", str(given)])
    assert "9" in "".join(capsys.readouterr())
    out = tmp_path / "fixations.csv"
    export = ["annotations", "export", "Pages", "--table", "fixations"]
    cli.main([*export, "--output", str(out)])
    table = pd.read_csv(out)
    assert table[["screen_id", "fixation_id", "eye"]].to_numpy().tolist() == [
        ["s2", 1, "L"]
    ]
    assert table["flagged"].tolist() == [True]


# ---------------------------------------------------------------------------
# In the app
# ---------------------------------------------------------------------------


def _dialog_app():
    import streamlit as st

    from scanpath_studio.dataio.item_annotations import WORDS, Item
    from scanpath_studio.ui import item_annotations_ui
    from tests.test_item_annotations import S1, _words

    if "_asked" not in st.session_state:
        st.session_state["_asked"] = True
        item_annotations_ui.ask(WORDS, S1, [Item("1"), Item("2")], "2 words")
    item_annotations_ui.render_dialog(_words())


def test_the_dialog_annotates_the_words_for_every_reader():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_dialog_app)
    at.session_state[ann.ANNOTATIONS_STATE_KEY] = {
        ("p2", "p2_t1", "s1"): {
            **ann.default_entry(),
            "words": [{"word_id": "1", "flagged": True, "tags": ["Theirs"]}],
        }
    }
    at.run(timeout=30)
    assert not at.exception
    at.multiselect(key="annotate_items_tags").set_value(["Rare"])
    at.checkbox(key="annotate_items_everyone").check()
    at.button(key="annotate_items_save").click().run()
    assert not at.exception
    store = at.session_state[ann.ANNOTATIONS_STATE_KEY]
    assert [m["tags"] for m in store[S1]["words"]] == [["Rare"], ["Rare"]]
    # The other reader's own flag and tag stay.
    assert store["p2", "p2_t1", "s1"]["words"] == [
        {"word_id": "1", "flagged": True, "tags": ["Rare", "Theirs"]},
        {"word_id": "2", "flagged": False, "tags": ["Rare"]},
    ]


def _data_page_app():
    from scanpath_studio.ui.annotations_ui import render_dataset_annotations
    from tests.test_item_annotations import _fixations, _words

    render_dataset_annotations(
        [("p1", "p1_t1"), ("p2", "p2_t1")],
        dataset_name="Pages",
        words=_words(),
        fixations=_fixations(),
    )


def test_the_data_page_lists_each_kind_in_its_own_table():
    from streamlit.testing.v1 import AppTest

    store: dict = {}
    change_items(store, FIXATIONS, S1, [Item("1", "L")], FLAG)
    change_items(store, WORDS, S1, [Item("1"), Item("3")], FLAG)
    at = AppTest.from_function(_data_page_app)
    at.session_state[ann.ANNOTATIONS_STATE_KEY] = store
    at.run(timeout=30)
    assert not at.exception
    # No trial is annotated, so it opens on the first table that has a row.
    assert at.dataframe[0].value["Fixation ID"].tolist() == ["1"]
    at.session_state["dataset_annotations_part"] = WORDS
    at.run()
    assert not at.exception
    assert at.dataframe[0].value["Word"].tolist() == ["The", "sat"]


def test_a_csv_is_written_from_the_store_of_the_run_that_offered_it(monkeypatch):
    """Streamlit calls a download's ``data`` outside the script run, where the
    session's store reads empty."""
    import streamlit as st

    from scanpath_studio.ui import annotations_ui

    store: dict = {}
    change_items(store, WORDS, S1, [Item("2")], FLAG)
    offered = {}
    monkeypatch.setattr(annotations_ui, "live_store", lambda: store)
    monkeypatch.setattr(
        annotations_ui.st,
        "download_button",
        lambda label, *, data, **_: offered.update({label: data}),
    )
    counts = {"trials": 0, "fixations": 0, "words": 1}
    annotations_ui._render_export(st, "Pages", counts, _words(), _fixations())
    monkeypatch.setattr(annotations_ui, "live_store", dict)
    table = pd.read_csv(io.StringIO(offered["Words (CSV)"]()))
    assert table[["word_id", "text", "flagged"]].to_numpy().tolist() == [
        [2, "cat", True]
    ]


def test_deleting_an_items_row_clears_that_item_only(monkeypatch):
    from scanpath_studio.ui import annotations_ui

    store: dict = {}
    both = [Item("1", "L"), Item("1", "R")]
    change_items(store, FIXATIONS, S1, both, Change(flagged=True, add=("a",)))
    monkeypatch.setattr(ann, "live_store", lambda: store)
    monkeypatch.setattr(annotations_ui, "_refresh_dataset_widgets", lambda note: None)
    table = item_table(store, FIXATIONS, fixations=_fixations())
    records = annotations_ui._item_records(table.iloc[:1])
    annotations_ui._delete_dataset_annotations(FIXATIONS, records)
    assert [m["eye"] for m in store[S1]["fixations"]] == ["R"]


# ---------------------------------------------------------------------------
# The Export bundle
# ---------------------------------------------------------------------------


def test_the_bundle_marks_the_annotated_rows(pages, tmp_path):
    """Every trial's file gets the columns once one trial has a mark of the
    kind; a kind with none adds nothing."""
    out = tmp_path / "bundle.zip"
    store: dict = {}
    change_items(store, FIXATIONS, S1, [Item("1", "L")], FLAG)
    notes = tmp_path / "annotations.json"
    notes.write_text(ann.serialize(store), encoding="utf-8")
    words, fixations = tmp_path / "words.csv", tmp_path / "fixations.csv"
    _words().to_csv(words, index=False)
    _fixations().to_csv(fixations, index=False)
    cli.main(
        [
            "export",
            *("--words", str(words), "--fixations", str(fixations)),
            *("--annotations", str(notes), "--output", str(out)),
            *("--formats", "none", "--tables", "fixations"),
        ]
    )
    flagged = []
    with zipfile.ZipFile(out) as bundle:
        names = [n for n in bundle.namelist() if n.endswith(".csv") and "fix" in n]
        assert names
        for name in names:
            table = pd.read_csv(bundle.open(name))
            assert {FLAGGED_COLUMN, TAGS_COLUMN} <= set(table.columns)
            flagged.append(table[table[FLAGGED_COLUMN]])
    rows = pd.concat(flagged)
    assert rows[["participant_id", "screen_id"]].to_numpy().tolist() == [["p1", "s1"]]
