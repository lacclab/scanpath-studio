"""Editing the authored text keeps the hand-placed fixations, and a destructive
edit can be undone one step.

Changing the stimulus keeps the fixations — id, X/Y, order and duration —
rather than replacing them with one default fixation per word. Regeneration is an explicit
action, and the draft it (or a deletion, a move, a restored file) replaced is
one click away. The editable draft also downloads as a draft file that
loads back on the screen and through the API.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import api, cli
from scanpath_studio.figures.authoring import (
    parse_authoring_document,
)
from tests.conftest import editor_key


def authoring_app():
    import streamlit as st

    from scanpath_studio.shared.constants import AUTHOR_CHOICE
    from scanpath_studio.ui.app import _apply_author_edits, render_authoring_source

    source = st.session_state.setdefault("data_source_choice", AUTHOR_CHOICE)
    # What the browser sends reaches the app in a callback, before the run.
    if sent := st.session_state.pop("probe_edits", None):
        _apply_author_edits(source, sent)
    _words, fixations = render_authoring_source()
    st.session_state["author_probe_fixations"] = fixations


def send_edits(at: AppTest, *edits: dict, first: int | None = None) -> None:
    """Have the next run get ``edits`` from the canvas, numbered on from the
    last one it applied."""
    canvas = at.session_state["_author_canvas"]
    first = canvas.applied + 1 if first is None else first
    at.session_state["probe_edits"] = {
        "document": canvas.document,
        "edits": [{**edit, "number": n} for n, edit in enumerate(edits, first)],
    }


def drafted(at: AppTest) -> pd.DataFrame:
    """The fixations of the draft on screen."""
    drafts = at.session_state["_manual_scanpath_drafts"]
    return drafts[at.session_state["data_source_choice"]][2]


def _custom_draft() -> AppTest:
    at = AppTest.from_function(authoring_app, default_timeout=30).run()
    at.text_area(key=editor_key(at, "author_text")).set_value("Read it twice.").run()
    _button(at, "Add one fixation per word").click().run()
    send_edits(
        at,
        {"type": "delete", "fixation_id": 3},
        {"type": "update", "fixation_id": 1, "x": 777, "duration_ms": 987},
    )
    return at.run()


def _fixations(at: AppTest) -> list[dict]:
    frame = at.session_state["author_probe_fixations"]
    return frame[["fixation_id", "x", "y", "duration_ms", "order_in_trial"]].to_dict(
        "records"
    )


def _button(at: AppTest, label: str):
    return next(button for button in at.button if button.label == label)


def test_a_punctuation_edit_keeps_every_authored_fixation():
    at = _custom_draft()
    before = _fixations(at)
    text = at.text_area(key=editor_key(at, "author_text"))
    text.set_value(text.value + "!").run()
    assert not at.exception
    assert _fixations(at) == before
    assert before[0]["x"] == 777.0 and before[0]["duration_ms"] == 987.0


def test_an_edit_sent_again_is_applied_once():
    """The browser repeats what no run has answered, so a run cut short by the
    next click loses nothing, and an answered edit is not made twice."""
    at = _custom_draft()
    place = {"type": "add", "x": 10, "y": 20, "duration_ms": 300}
    first = at.session_state["_author_canvas"].applied + 1
    send_edits(at, place)
    at.run()
    send_edits(at, place, {**place, "x": 30}, first=first)
    at.run()
    assert drafted(at)["x"].tolist()[2:] == [10, 30]
    _button(at, "Undo").click().run()
    assert drafted(at)["x"].tolist()[2:] == [10]
    # An edit of the drawing that was open before is not for this one.
    send_edits(at, place)
    at.session_state["_author_canvas"].document += 1
    at.run()
    assert len(drafted(at)) == 3


def test_an_edit_that_cannot_be_made_says_why_and_changes_nothing():
    at = _custom_draft()
    before = _fixations(at)
    send_edits(at, {"type": "update", "fixation_id": 1, "duration_ms": -1})
    at.run()
    assert "above 0 ms" in at.error[0].value
    assert _fixations(at) == before
    at.run()
    assert not at.error


def test_an_edit_whose_callback_was_cut_short_is_applied_by_the_next_run():
    from types import SimpleNamespace

    from scanpath_studio.ui import app, authoring_component

    at = _custom_draft()
    canvas = at.session_state["_author_canvas"]
    edit = {"type": "delete", "fixation_id": 1, "number": canvas.applied + 1}
    sent = {"document": canvas.document, "edits": [edit]}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(authoring_component, "sent_edits", lambda: sent)
        at.run()
        assert drafted(at)["fixation_id"].tolist() == [2]
        # A button pressed right after it finds it made: Undo takes it back.
        edit["number"] += 1
        edit["fixation_id"] = 2
        _button(at, "Undo").click().run()
    assert drafted(at)["fixation_id"].tolist() == [2]
    assert not _button(at, "Redo").disabled

    # Undo, too, is one step wherever the next click falls: the text box catches
    # up with the draft, not the draft with the text box.
    text = at.text_area(key=editor_key(at, "author_text"))
    text.set_value("Read it").run()
    state = at.session_state
    drafts, (undo, redo) = (
        state["_manual_scanpath_drafts"],
        state["_author_history"][state["data_source_choice"]],
    )
    book = app._AuthorDraft(
        state["data_source_choice"], drafts, undo, redo, state["_author_canvas"]
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(app, "_AuthorDraft", SimpleNamespace(read=lambda _: book))
        app._step_author_history(book.source)
    at.run()
    assert at.text_area(key=editor_key(at, "author_text")).value == "Read it twice."
    assert len(redo) == 1


def test_a_fixation_left_outside_the_canvas_is_called_out():
    at = _custom_draft()
    send_edits(at, {"type": "update", "fixation_id": 2, "y": 900})
    at.run()
    assert "Outside the canvas: fixation 2." in at.warning[0].value


def test_a_moved_word_is_saved_and_undone_with_the_draft():
    at = _custom_draft()
    send_edits(at, {"type": "move_word", "word_id": 2, "x": 400, "y": 300})
    at.run()
    _button(at, "Undo").click().run()
    assert "word_positions" not in _layout(at)
    _button(at, "Redo").click().run()
    assert _layout(at)["word_positions"] == {2: (400.0, 300.0)}
    _button(at, "Save dataset").click().run()
    [saved] = at.session_state["_datasets"].values()
    assert saved["words"].loc[1, ["x", "y"]].tolist() == [400, 300]
    assert parse_authoring_document(saved["authoring"]).layout["word_positions"]


def _layout(at: AppTest) -> dict:
    drafts = at.session_state["_manual_scanpath_drafts"]
    return drafts[at.session_state["data_source_choice"]][1]


def test_new_text_moves_no_fixation_and_undo_brings_both_back():
    at = _custom_draft()
    before, words = _fixations(at), drafted(at)["word_id"].fillna(0).tolist()
    text = at.text_area(key=editor_key(at, "author_text"))
    text.set_value("Something else entirely").run()
    assert _fixations(at) == before
    assert not at.warning
    _button(at, "Undo").click().run()
    assert at.text_area(key=editor_key(at, "author_text")).value == "Read it twice."
    assert drafted(at)["word_id"].fillna(0).tolist() == words


def test_reset_is_explicit_and_restore_brings_the_draft_back():
    at = _custom_draft()
    before = _fixations(at)
    _button(at, "Reset to one fixation per word").click().run()
    reset = _fixations(at)
    assert len(reset) > 2 and all(row["duration_ms"] == 220 for row in reset)
    _button(at, "Undo").click().run()
    assert _fixations(at) == before
    # Redo reapplies the reset.
    _button(at, "Redo").click().run()
    assert _fixations(at) == reset


def test_save_uses_edits_submitted_with_the_button():
    at = _custom_draft()
    at.text_area(key=editor_key(at, "author_text")).set_value("Read it twice!")
    at.checkbox(key=editor_key(at, "author_right_to_left")).check()
    next(box for box in at.text_input if box.label == "Dataset name").set_value("RTL")
    _button(at, "Save dataset").click().run()
    assert not at.exception
    saved = at.session_state["_datasets"]["RTL"]
    document = parse_authoring_document(saved["authoring"])
    assert document.text == "Read it twice!"
    assert document.layout["right_to_left"] == 1
    assert saved["words"].iloc[0]["x"] > saved["words"].iloc[-1]["x"]
    assert saved["fixations"].iloc[0]["duration_ms"] == 987.0


def test_the_downloaded_file_round_trips(tmp_path, monkeypatch):
    from streamlit.delta_generator import DeltaGenerator

    downloads = {}
    real_download = DeltaGenerator.download_button

    def capture(host, label, **kwargs):
        downloads[label] = kwargs["data"]
        return real_download(host, label, **kwargs)

    monkeypatch.setattr(DeltaGenerator, "download_button", capture)
    at = _custom_draft()
    download = next(
        element
        for element in at.download_button
        if "Download draft (JSON)" in str(element.proto.label)
    )
    payload = downloads["Download draft (JSON)"]()
    assert download.proto.label == "Download draft (JSON)"
    document = parse_authoring_document(payload)
    assert document.text == at.text_area(key=editor_key(at, "author_text")).value
    events = document.events
    assert list(events["fixation_id"]) == [1, 2]
    assert events.loc[0, "x"] == 777.0 and events.loc[0, "duration_ms"] == 987.0
    path = tmp_path / "scanpath.json"
    path.write_text(payload, encoding="utf-8")
    _words, fixations = api.load_authored_scanpath(path)
    assert fixations[["x", "duration_ms"]].iloc[0].tolist() == [777.0, 987.0]
    assert json.loads(payload)["schema"] == 2
    # …and Share → Code's CLI line renders it.
    out = tmp_path / "authored.html"
    cli.main(["render", "--authoring", str(path), "-o", str(out)])
    assert out.stat().st_size > 0
