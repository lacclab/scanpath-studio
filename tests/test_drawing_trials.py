"""Exercise the drawing editor's trial switch, local histories and dataset save."""

from streamlit.testing.v1 import AppTest

from scanpath_studio.dataio.readings import reading_key
from scanpath_studio.figures.authored_trials import parse_trials, trials_json
from scanpath_studio.shared.session_keys import SINGLE_TRIAL_ID
from scanpath_studio.ui.drawing_trials import BOOKS
from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY
from tests.conftest import editor_key, widget_named
from tests.test_authoring_drafts import (
    _button,
    _custom_draft,
    authoring_app,
    on_canvas,
    send_edits,
)


def _click(at, label):
    _button(at, label).click().run()
    assert not at.exception


def _switch(at, index):
    widget_named(at.selectbox, "Current trial").select(index).run()
    assert not at.exception
    assert widget_named(at.selectbox, "Current trial").value == index


def _add(at, start="Same passage, empty path", text=""):
    _click(at, "Add trial")
    source = widget_named(at.selectbox, "Starting point")
    if source.value != start:
        source.select(start).run()
    if text:
        widget_named(at.text_area, "New passage").set_value(text)
    # The dialog's fields come after the ones of the trial on screen.
    for label, value in (
        ("Participant ID", "P02"),
        ("Trial name", "Rereading"),
        ("Condition", "Practice"),
    ):
        [_, field] = [box for box in at.text_input if box.label == label]
        field.set_value(value)
    _click(at, "Create trial")
    assert widget_named(at.selectbox, "Current trial").value == 1


def _drawing(at):
    return at.session_state[BOOKS][at.session_state["data_source_choice"]]


def _undo_steps(at):
    undo, _ = at.session_state["_author_history"][
        at.session_state["data_source_choice"]
    ]
    return len(undo)


def _detail(at, label, value):
    widget_named(at.text_input, label).set_value(value).run()
    assert not at.exception


def test_a_switch_commits_the_outgoing_rows_and_keeps_undo_with_their_trial():
    at = _custom_draft()
    _add(at, "Copy passage and fixations")
    assert _undo_steps(at) == 0
    # An edit can arrive with the click that switches the trial.
    send_edits(at, {"type": "update", "fixation_id": 1, "duration_ms": 345})
    _switch(at, 0)
    assert _drawing(at).current.events.iloc[0]["duration_ms"] == 987
    on_canvas(at, "clear")
    _switch(at, 1)
    assert _drawing(at).current.events.iloc[0]["duration_ms"] == 345
    on_canvas(at, "undo")
    assert _drawing(at).current.events.iloc[0]["duration_ms"] == 987
    _switch(at, 0)
    assert _drawing(at).current.events.empty
    on_canvas(at, "undo")
    assert len(_drawing(at).current.events) == 2
    _switch(at, 1)
    on_canvas(at, "redo")
    assert _drawing(at).current.events.iloc[0]["duration_ms"] == 345


def test_a_shared_passage_splits_only_when_its_text_changes():
    at = _custom_draft()
    _add(at)
    first, other = _drawing(at).trials
    assert first.text_id == other.text_id and first.trial_id != other.trial_id
    assert other.events.empty
    on_canvas(at, "one_per_word")
    at.text_area(key=editor_key(at, "author_text")).set_value("A new sentence.")
    _switch(at, 0)
    first, other = _drawing(at).trials
    assert first.text == "Read it twice." and other.text == "A new sentence."
    assert other.text_id != first.text_id
    _switch(at, 1)
    assert widget_named(at.text_input, "Text ID").value == other.text_id
    on_canvas(at, "undo")
    assert _drawing(at).current.text_id == first.text_id
    assert widget_named(at.text_input, "Text ID").value == first.text_id


def test_a_new_passage_starts_with_its_words_in_their_lines():
    at = _custom_draft()
    box = {"x": 400, "y": 300, "width": 90, "height": 50}
    on_canvas(at, {"type": "place_word", "word_id": 2, **box})
    _add(at, "New passage", "Another text.")
    first, new = _drawing(at).trials
    assert "word_boxes" in first.layout
    assert "word_boxes" not in new.layout


def test_a_trials_details_are_edited_beside_its_text():
    at = _custom_draft()
    _add(at, "New passage", "Another text.")
    _detail(at, "Text ID", "reef")
    _detail(at, "Condition", " Test ")
    assert _drawing(at).current.text_id == "reef"
    assert _drawing(at).current.condition == "Test"
    # Two texts cannot share an ID, and a trial's readers must differ.
    _detail(at, "Text ID", _drawing(at).trials[0].text_id)
    assert "already has the ID" in at.error[0].value
    assert widget_named(at.text_input, "Text ID").value == "reef"
    _switch(at, 0)
    assert not at.error
    assert widget_named(at.text_input, "Condition").value == ""


def test_removing_a_trial_opens_the_one_that_is_left():
    at = _custom_draft()
    _add(at, "New passage", "Another text.")
    _click(at, "Remove this trial")
    assert [trial.text for trial in _drawing(at).trials] == ["Read it twice."]
    assert at.text_area(key=editor_key(at, "author_text")).value == "Read it twice."


def test_an_empty_trial_blocks_dataset_save_even_after_switching_away():
    at = _custom_draft()
    _add(at)
    _switch(at, 0)
    assert _button(at, "Save dataset").disabled
    assert not widget_named(at.download_button, "Download draft (JSON)").disabled
    _switch(at, 1)
    on_canvas(at, "one_per_word")
    assert not _button(at, "Save dataset").disabled


def test_loading_a_multitrial_draft_waits_before_replacing_current_work():
    source = _custom_draft()
    _add(source, "New passage", "Different passage.")
    payload = trials_json(_drawing(source).trials).encode()

    at = _custom_draft()
    at.file_uploader[0].upload("drawing.json", payload).run()
    assert not at.exception and len(_drawing(at).trials) == 1
    _click(at, "Replace drawing")
    assert len(_drawing(at).trials) == 2
    assert _undo_steps(at) == 0
    _switch(at, 1)
    assert _drawing(at).current.text == "Different passage."
    assert _drawing(at).current.events.empty
    assert _drawing(at).current.participant_id == "P02"


def test_the_draft_download_keeps_both_trials_but_the_link_shares_only_one(monkeypatch):
    import streamlit as st

    from scanpath_studio.shared.constants import AUTHOR_CHOICE
    from scanpath_studio.ui.url_state import _build_share_query, _render_draft_download

    at = _custom_draft()
    _add(at, "New passage", "Different passage.")
    download = {}
    state = {key: at.session_state[key] for key in (BOOKS, "_manual_scanpath_drafts")}
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(
        st, "download_button", lambda label, **options: download.update(options)
    )
    _render_draft_download(AUTHOR_CHOICE, {})
    assert len(parse_trials(download["data"])) == 2
    query, notes = _build_share_query(AUTHOR_CHOICE)
    assert "Different" in query and "twice" not in query and "P02" not in query
    assert any("only the current drawing" in note for note in notes)


def test_hand_drawn_sample_code_selects_the_active_trial_in_the_full_draft():
    from scanpath_studio.ui.url_state import SHARE_CODE, SHARE_SECTION_KEY
    from tests.conftest import APP_SCRIPT, SUBTAB_KEY, SUBTAB_SHARE

    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    at.query_params["source"] = "manual_sample"
    at.run()
    at.button(key="edit_drawing_btn").click().run()
    _add(at, "Copy passage and fixations")
    first, active = parse_trials(trials_json(_drawing(at).trials))
    assert active.trial_id != first.trial_id
    at.button(key="cancel_authoring").click().run()

    at.session_state[SUBTAB_KEY] = SUBTAB_SHARE
    at.session_state[SHARE_SECTION_KEY] = SHARE_CODE
    at.run()
    assert not at.exception
    code = at.session_state["_snippet_code_current"]
    assert f"participant={active.participant_id!r}" in code.python
    assert f"trial={active.trial_id!r}" in code.python
    assert f"-p {active.participant_id}" in code.cli
    assert f"-t {active.trial_id}" in code.cli


def _save_and_reopen():
    at = _custom_draft()
    _add(at, "New passage", "Look again.")
    on_canvas(at, "one_per_word")
    widget_named(at.text_input, "Dataset name").set_value("Practice readings")
    _click(at, "Save dataset")
    name = at.session_state["_pending_source_choice"]
    stored = at.session_state["_datasets"][name]
    first, second = parse_trials(stored["authoring"])
    pending = at.session_state[PENDING_TRIAL_KEY]
    assert (pending["participant_id"], pending["trial_id"]) == (
        second.participant_id,
        second.trial_id,
    )
    assert set(stored["filter_fields"]) == {"trial_name", "condition"}
    assert second.text == "Look again." and first.text_id != second.text_id
    assert (second.participant_id, second.trial_name, second.condition) == (
        "P02",
        "Rereading",
        "Practice",
    )
    assert stored["fixations"]["duration_ms"].tolist() == [987, 220, 220, 220]
    assert stored["words"]["text"].tolist() == [
        "Read",
        "it",
        "twice.",
        "Look",
        "again.",
    ]

    # Reopen from the trial that was selected in Scanpath View.
    editor = AppTest.from_function(authoring_app, default_timeout=30)
    editor.session_state["_datasets"] = {name: stored}
    editor.session_state["data_source_choice"] = name
    editor.session_state[SINGLE_TRIAL_ID] = reading_key(
        second.participant_id, second.trial_id
    )
    editor.run()
    assert not editor.exception
    assert widget_named(editor.selectbox, "Current trial").value == 1
    return editor, name, stored


def test_save_reopen_and_edit_the_second_trial_of_a_named_dataset():
    editor, name, stored = _save_and_reopen()
    first, second = parse_trials(stored["authoring"])
    _detail(editor, "Condition", "Test")
    # The longer passage makes the stored canvas grow.
    longer = "Look again." + "\nMore" * 9
    editor.text_area(key=editor_key(editor, "author_text")).set_value(longer)
    _click(editor, "Save changes")
    saved = editor.session_state["_datasets"][name]
    original, revised = parse_trials(saved["authoring"])
    assert original.text == first.text and original.events.equals(first.events)
    assert revised.text == longer and revised.trial_id == second.trial_id
    assert revised.condition == "Test"
    assert saved["setup"]["canvas_height"] > stored["setup"]["canvas_height"]


def test_an_independent_passage_keeps_its_id_even_when_the_text_matches():
    editor, name, _ = _save_and_reopen()
    first, second = _drawing(editor).trials
    editor.text_area(key=editor_key(editor, "author_text")).set_value(first.text).run()
    assert _drawing(editor).current.text_id == second.text_id
    on_canvas(editor, "undo")
    _click(editor, "Save changes")
    saved = parse_trials(editor.session_state["_datasets"][name]["authoring"])[1]
    assert saved.text == second.text and saved.text_id == second.text_id


def test_changing_a_saved_readers_id_requires_a_copy():
    editor, name, stored = _save_and_reopen()
    _detail(editor, "Participant ID", "P03")
    assert _button(editor, "Save changes").disabled
    _click(editor, "Save as copy")
    copied = editor.session_state["_pending_source_choice"]
    assert copied != name
    datasets = editor.session_state["_datasets"]
    assert datasets[name]["authoring"] == stored["authoring"]
    assert parse_trials(datasets[copied]["authoring"])[1].participant_id == "P03"
