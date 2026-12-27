"""Editing the authored text keeps the hand-placed fixations, and a destructive
edit can be undone one step.

Changing the stimulus keeps the fixations — id, X/Y, order and duration —
rather than replacing them with one default fixation per word, and only a
target word the edit changed is flagged. Regeneration is an explicit
action, and the draft it (or a deletion, a move, a restored file) replaced is
one click away. The editable draft also downloads as a draft file that
loads back on the screen and through the API.
"""

from __future__ import annotations

import json

import pandas as pd
from streamlit.testing.v1 import AppTest

from scanpath_studio import api, cli
from scanpath_studio.figures.authoring import (
    layout_text,
    parse_authoring_document,
    stale_target_words,
    unresolved_targets,
)
from tests.conftest import editor_key


def authoring_app():
    import streamlit as st

    from scanpath_studio.shared.constants import AUTHOR_CHOICE
    from scanpath_studio.ui.app import render_authoring_source

    st.session_state.setdefault("data_source_choice", AUTHOR_CHOICE)
    _words, fixations = render_authoring_source()
    st.session_state["author_probe_fixations"] = fixations


def _custom_draft() -> AppTest:
    at = AppTest.from_function(authoring_app, default_timeout=30).run()
    at.text_area(key=editor_key(at, "author_text")).set_value("Read it twice.").run()
    _button(at, "Add one fixation per word").click().run()
    events = at.session_state["_authored_events_frame"].head(2).copy()
    events.loc[0, ["x", "duration_ms"]] = [777.0, 987.0]
    at.session_state["_authored_events_frame"] = events
    revision = "_author_events_editor_revision"
    current = at.session_state[revision] if revision in at.session_state else 0
    at.session_state[revision] = current + 1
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
    assert not any("target word" in w.value for w in at.warning)


def test_a_reflow_flags_stale_targets_instead_of_moving_anything():
    at = _custom_draft()
    before = _fixations(at)
    at.text_area(key=editor_key(at, "author_text")).set_value(
        "Something else entirely"
    ).run()
    assert _fixations(at) == before
    warning = next(w.value for w in at.warning if "target word" in w.value)
    assert "fixation ID 1 → word 1" in warning and "fixation ID 2 → word 2" in warning
    _button(at, "Clear those target words").click().run()
    assert at.session_state["_authored_events_frame"]["word_id"].isna().all()
    assert not any("target word" in w.value for w in at.warning)
    assert _fixations(at) == before


def test_putting_the_text_back_resolves_the_flag():
    at = _custom_draft()
    original = at.text_area(key=editor_key(at, "author_text")).value
    at.text_area(key=editor_key(at, "author_text")).set_value(
        "Something else entirely"
    ).run()
    assert any("target word" in w.value for w in at.warning)
    at.text_area(key=editor_key(at, "author_text")).set_value(original).run()
    assert not any("target word" in w.value for w in at.warning)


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


def test_redo_and_undo_restore_target_warnings_with_the_draft():
    at = _custom_draft()
    original = at.text_area(key=editor_key(at, "author_text")).value
    at.text_area(key=editor_key(at, "author_text")).set_value(
        "Different words here"
    ).run()
    warning = next(w.value for w in at.warning if "target word" in w.value)
    _button(at, "Undo").click().run()
    assert at.text_area(key=editor_key(at, "author_text")).value == original
    _button(at, "Redo").click().run()
    assert any(w.value == warning for w in at.warning)
    _button(at, "Clear those target words").click().run()
    _button(at, "Undo").click().run()
    assert any(w.value == warning for w in at.warning)


def test_stale_targets_ignore_punctuation_and_case():
    old = layout_text("The cat sat.")
    events = pd.DataFrame(
        {
            "fixation_id": [1, 2, 3],
            "order_in_trial": [1, 2, 3],
            "word_id": [1, 2, 3],
            "x": [1.0, 2.0, 3.0],
            "y": [1.0, 1.0, 1.0],
            "duration_ms": [200, 200, 200],
        }
    )
    assert stale_target_words(old, layout_text("the cat sat!"), events) == {}
    stale = stale_target_words(old, layout_text("The dog"), events)
    assert stale == {2: (2, "cat"), 3: (3, "sat")}
    assert unresolved_targets(stale, layout_text("The dog"), events) == {2: 2, 3: 3}
    assert unresolved_targets(stale, old, events) == {}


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


def test_draft_follows_unique_words_only():
    from scanpath_studio.figures.authoring import default_events, follow_target_words

    old = layout_text("One cat and another cat")
    new = layout_text("Now one cat and another cat")
    events = default_events(old)
    updated = follow_target_words(old, new, events, {3: (3, "stale")})
    assert updated["word_id"].tolist() == [2, 2, 3, 5, 5]
    assert events["word_id"].tolist() == [1, 2, 3, 4, 5]
    assert events.drop(columns="word_id").equals(updated.drop(columns="word_id"))
