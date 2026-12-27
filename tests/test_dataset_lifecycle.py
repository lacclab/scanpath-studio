"""Removing a dataset forgets it everywhere in the session.

A dataset's session state is spread over keys that different modules own: its
filters (`_filter_stash`), the reading each picker was last on
(`_trial_by_dataset`), its *Loaded* status, Compare B's pointer to it, the
editor open on it, its annotations, metadata, description, credit, image
folder and identity. A removal that misses one leaves the token behind, and
the next dataset to take the same token (the wizard reuses a free name)
inherits it: it opens filtered, on another dataset's reading, marked Loaded.

So these tests drive the real flow (open, filter, compare, edit, remove
through the confirmation's own button) and then search the whole session for
the token. A per-dataset key these steps create is caught here when it is
added, unless removing a dataset forgets it too.
"""

from __future__ import annotations

import re

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import api
from scanpath_studio.dataio.readings import reading_key
from scanpath_studio.shared.constants import (
    DATA_LIBRARY,
    DATASET_EDITOR_OPEN_KEY,
    DEMO_CHOICE,
    VIEW_SCANPATH,
)
from scanpath_studio.ui import app, dialogs
from tests.conftest import APP_SCRIPT, editor_key, pin_data_view, pin_view

#: Distinctive, so no default name or label in the app matches it by chance.
TOKEN = "Pilot study 7"


@pytest.fixture(autouse=True)
def _confirmation_drawn_inline(monkeypatch):
    """AppTest does not run an `st.dialog` body; drawn inline, the real
    Remove button can be clicked."""
    monkeypatch.setattr(
        app, "_delete_confirmation_dialog", app._delete_confirmation_dialog.__wrapped__
    )


def _upload(text: str = "Read this short line") -> dict:
    """Two readers of one text: with one, the app draws no participant filter."""
    words, fixations = api.build_authored_scanpath(text)
    readers = ("reader", "second_reader")
    return {
        "words": pd.concat(
            [words.assign(participant_id=r, trial_id="t1") for r in readers],
            ignore_index=True,
        ),
        "fixations": pd.concat(
            [fixations.assign(participant_id=r, trial_id="t1") for r in readers],
            ignore_index=True,
        ),
        "raw_gaze": pd.DataFrame(),
        "filter_fields": [],
        "composite_trial_columns": [],
    }


def _names(text: object, token: str) -> bool:
    """Whether `text` names `token`, alone or as one part of a composite key."""
    return isinstance(text, str) and bool(
        re.search(rf"(^|[|\x1f/]){re.escape(token)}($|[|\x1f/])", text)
    )


def _references(value, token: str, path: str) -> list[str]:
    """Every place inside `value` that names `token`."""
    if isinstance(value, str):
        return [path] if _names(value, token) else []
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if _names(key, token) or (isinstance(key, tuple) and token in key):
                found.append(f"{path}[{key!r}]")
            found += _references(item, token, f"{path}[{key!r}]")
    elif isinstance(value, (list, tuple, set, frozenset)):
        for index, item in enumerate(value):
            found += _references(item, token, f"{path}[{index}]")
    return found


def _left_behind(at: AppTest, token: str) -> list[str]:
    return sorted(
        path
        for key in at.session_state
        for path in _references(at.session_state[key], token, str(key))
        + ([str(key)] if _names(key, token) else [])
    )


def _remove(at: AppTest, token: str) -> None:
    """The Data page's Remove: arm the confirmation, then press its button.
    The token must be all over the session first, or the walk proves nothing."""
    assert len(_left_behind(at, token)) > 3, "the dataset never took hold"
    pin_data_view(at, section=DATA_LIBRARY)
    at.run()
    at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.RemoveDataset(token)
    at.run()
    at.button(key="dataset_delete_confirm").click().run()
    assert not at.exception, at.exception
    assert token not in at.session_state["_datasets"]


def _session(**state) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["_datasets"] = {TOKEN: _upload()}
    for key, value in state.items():
        at.session_state[key] = value
    pin_view(at, VIEW_SCANPATH)
    at.run()
    assert not at.exception, at.exception
    return at


def _back_on_scanpath(at: AppTest) -> None:
    pin_view(at, VIEW_SCANPATH)
    at.run()
    at.run()
    assert not at.exception, at.exception


@pytest.mark.timeout(300)
def test_removing_the_open_dataset_leaves_no_trace():
    at = _session(data_source_choice=TOKEN)
    at.session_state["filter_participants"] = ["reader"]  # as a user leaves it
    at.run()
    design = at.session_state["_quick_view_selection"]
    _remove(at, TOKEN)
    assert _left_behind(at, TOKEN) == []
    # The design in force stays highlighted on the dataset that opens next.
    _back_on_scanpath(at)
    assert at.session_state["_quick_view_selection"] == design


@pytest.mark.timeout(300)
def test_removing_a_dataset_opened_earlier_leaves_no_trace():
    """Opened, filtered, then left for another: its filters wait in the stash."""
    at = _session(data_source_choice=TOKEN)
    at.session_state["filter_participants"] = ["reader"]
    at.run()
    at.session_state["_pending_source_choice"] = DEMO_CHOICE
    at.run()
    assert (TOKEN, None) in at.session_state["_filter_stash"]
    _remove(at, TOKEN)
    assert _left_behind(at, TOKEN) == []


@pytest.mark.timeout(300)
def test_removing_the_dataset_compare_b_shows_leaves_no_trace():
    at = _session(
        data_source_choice=DEMO_CHOICE, single_compare_toggle=True, cmp_dataset=TOKEN
    )
    at.run()
    assert at.session_state["_compare_source_resolved"] == TOKEN
    _remove(at, TOKEN)
    assert _left_behind(at, TOKEN) == []


@pytest.mark.timeout(300)
def test_removing_the_dataset_compare_c_shows_leaves_no_trace():
    at = _session(
        data_source_choice=DEMO_CHOICE,
        single_compare_toggle=True,
        single_compare_extra_count=1,
        single_compare2_dataset=TOKEN,
    )
    at.run()
    assert at.session_state["_compare2_source_resolved"] == TOKEN
    _remove(at, TOKEN)
    assert _left_behind(at, TOKEN) == []


@pytest.mark.timeout(300)
def test_removing_the_dataset_being_edited_closes_the_editor():
    """Left open, the editor would sit on the next dataset with this one's
    name, and ✅ Save changes would rename that dataset."""
    at = _session(data_source_choice=TOKEN)
    at.session_state[DATASET_EDITOR_OPEN_KEY] = True
    pin_data_view(at)
    at.run()
    assert not at.exception, at.exception
    _remove(at, TOKEN)
    assert DATASET_EDITOR_OPEN_KEY not in at.session_state, "the editor stayed open"
    assert _left_behind(at, TOKEN) == []


@pytest.mark.timeout(300)
def test_a_dataset_added_again_under_the_same_name_starts_clean():
    """The wizard hands a removed dataset's free name to the next upload; it
    opens unfiltered and on its own first trial."""
    at = _session(
        data_source_choice=TOKEN, single_trial_id=reading_key("second_reader", "t1")
    )
    at.session_state["filter_participants"] = ["reader", "second_reader"]
    at.run()
    _remove(at, TOKEN)
    at.session_state["_datasets"][TOKEN] = _upload("A different study entirely")
    at.session_state["_pending_source_choice"] = TOKEN
    _back_on_scanpath(at)
    assert at.session_state["data_source_choice"] == TOKEN
    assert not at.session_state["_trial_filters_raw"].get("filter_participants")
    assert "second_reader" not in str(at.session_state["single_trial_id"])


class _FakeSt:
    """The slice of `streamlit` that saving a drawing touches."""

    def __init__(self, session: dict) -> None:
        self.session_state = session


def test_saving_a_drawing_takes_its_annotations_and_metadata_along(monkeypatch):
    """A draft's notes and attached tables were made on the scanpath being
    saved, so the saved dataset owns them, and the next draft starts without."""
    import scanpath_studio.dataio.annotations as annotations_mod
    from scanpath_studio.dataio import metadata
    from scanpath_studio.figures.authoring import (
        authoring_json,
        layout_text,
        sample_draft,
    )
    from scanpath_studio.shared.constants import AUTHOR_CHOICE
    from scanpath_studio.ui import wizard

    session: dict = {"data_source_choice": AUTHOR_CHOICE}
    fake = _FakeSt(session)
    monkeypatch.setattr(app, "st", fake)
    monkeypatch.setattr(wizard, "st", fake)
    annotations_mod.activate_dataset(session, AUTHOR_CHOICE)
    session["trial_annotations"] = {
        ("p1", "t1"): {"star": True, "tags": [], "note": ""}
    }
    metadata.activate_dataset(session, AUTHOR_CHOICE)
    session[metadata.SESSION_KEY] = metadata.Grain.PARTICIPANT.build(
        pd.DataFrame({"participant_id": ["p1"], "age": [31]}),
        "participant_id",
        source_name="readers.csv",
    )
    text, layout, events = sample_draft()
    payload = {
        "words": layout_text(text, **layout),
        "fixations": pd.DataFrame({"duration_ms": [200]}),
        "authoring": authoring_json(text, events, layout=layout),
        "setup": {"canvas_width": 800, "canvas_height": 400},
    }

    app._save_authored_dataset("Pilot", payload)
    saved = session["_pending_source_choice"]
    assert saved != AUTHOR_CHOICE

    annotations_mod.activate_dataset(session, saved)
    assert session["trial_annotations"][("p1", "t1")]["star"] is True
    metadata.activate_dataset(session, saved)
    assert session[metadata.SESSION_KEY].source_name == "readers.csv"
    metadata.activate_dataset(session, AUTHOR_CHOICE)
    assert metadata.SESSION_KEY not in session, "the next draft inherits the table"


def _other_study() -> dict:
    """A one-reader upload with none of the demo's measure columns."""
    words, fixations = api.build_authored_scanpath("A different study entirely")
    return {
        "words": words.assign(participant_id="r1", trial_id="t1"),
        "fixations": fixations.assign(participant_id="r1", trial_id="t1"),
        "raw_gaze": pd.DataFrame(),
        "filter_fields": [],
        "composite_trial_columns": [],
    }


def _switch(at: AppTest, dataset: str) -> None:
    at.session_state["_pending_source_choice"] = dataset
    at.run()
    at.run()
    assert not at.exception, at.exception


#: A user's choice of columns only the demo has.
_DEMO_ONLY_CHOICES = {
    "global_color_by": "next_saccade_amplitude_deg",
    "global_word_hover_fields": ["text", "gpt2_surprisal", "word_id"],
}


@pytest.mark.timeout(300)
def test_a_trip_to_another_dataset_keeps_choices_it_cannot_show():
    """Colour by a column, or hover a field, that the next dataset lacks: the
    control falls back there, and the choice is back on returning."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["_datasets"] = {"Other": _other_study()}
    at.session_state["plot_menu_fix"] = True
    for key, value in _DEMO_ONLY_CHOICES.items():
        at.session_state[key] = value
    pin_view(at, VIEW_SCANPATH)
    at.run()
    at.run()
    assert not at.exception, at.exception
    _switch(at, "Other")
    assert at.session_state["global_color_by"] != "next_saccade_amplitude_deg"
    old_picker = at.selectbox(key=editor_key(at, "global_color_by"))._widget_state
    _switch(at, "Bundled demo")
    assert at.selectbox(key=editor_key(at, "global_color_by")).id != old_picker.id
    states = at._tree.get_widget_states()
    states.widgets.extend([old_picker])
    at._run(states)
    assert not at.exception, at.exception
    for key, value in _DEMO_ONLY_CHOICES.items():
        assert at.session_state[key] == value, key


@pytest.mark.timeout(300)
def test_a_choice_made_on_the_other_dataset_wins():
    """Set aside is not forced back: a control changed while away keeps the
    new choice."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["_datasets"] = {"Other": _other_study()}
    at.session_state["global_word_hover_fields"] = ["text", "gpt2_surprisal"]
    pin_view(at, VIEW_SCANPATH)
    at.run()
    _switch(at, "Other")
    at.session_state["global_word_hover_fields"] = ["word_id"]
    at.run()
    _switch(at, "Bundled demo")
    assert at.session_state["global_word_hover_fields"] == ["word_id"]


# --- The held choices, on a plain session --------------------------------------


@pytest.fixture()
def rail(monkeypatch):
    """`_seed_viz_state` on a plain dict session, as each dataset's run seeds
    the rail: ``rail.seed("demo")`` / ``rail.seed("other")``."""
    from scanpath_studio.ui import controls

    session: dict = {}
    monkeypatch.setattr(controls.st, "session_state", session)
    demo = api.load_sample_data(names="canonical")
    other = _other_study()
    other["words"] = other["words"].assign(is_target=True)
    frames = {"demo": demo, "other": (other["words"], other["fixations"])}

    class Rail:
        state = session

        @staticmethod
        def seed(dataset: str) -> None:
            session["data_source_choice"] = (
                "Bundled demo" if dataset == "demo" else "Other"
            )
            words, fixations = frames[dataset]
            controls._seed_viz_state(fixations, words)

    return Rail


def test_a_choice_made_away_wins_over_a_fallback_of_nothing(rail):
    """The highlight column falls back to no column on a dataset without it.
    A column picked there is a newer choice, and the held one stays gone."""
    from scanpath_studio.ui import controls

    rail.seed("demo")
    held = next(
        c
        for c in controls.highlight_column_options(api.load_sample_data()[0])
        if c != "is_in_aspan"
    )
    rail.state["global_highlight_column"] = held
    rail.seed("demo")
    rail.seed("other")
    assert rail.state.get("global_highlight_column") is None
    rail.state["global_highlight_column"] = "is_target"
    rail.seed("other")
    rail.seed("demo")
    assert rail.state.get("global_highlight_column") != held


@pytest.mark.parametrize("applied", ["reset", "design"])
def test_what_is_applied_while_away_replaces_a_held_choice(rail, applied):
    """A reset or a design applied on the other dataset decides the rail: the
    held colour does not come back over it, even though the colour it sets is
    the fallback's."""
    from scanpath_studio.ui import controls

    rail.seed("demo")
    rail.state["global_color_by"] = "next_saccade_amplitude_deg"
    rail.seed("other")
    assert rail.state[controls._SET_ASIDE_KEY]
    if applied == "reset":
        controls.reset_viz_settings()
    else:
        controls._apply_view_preset_state(rail.state, "scanpath", {})
    rail.seed("other")
    rail.seed("demo")
    assert rail.state["global_color_by"] != "next_saccade_amplitude_deg"


def test_other_pickers_drop_what_their_options_lack(rail):
    """Only the rail's column choices are held. The participant, text and
    Corpus Analysis pickers change options with every filter, so theirs are
    dropped, as before."""
    from scanpath_studio.ui import controls, rail_form

    rail.state["pgrp_view"] = "gone"
    rail_form.drop_stale("pgrp_view", ["kept"])
    rail.state["corpus_fields"] = ["kept", "gone"]
    rail_form.drop_stale_multi("corpus_fields", ["kept"])
    assert "pgrp_view" not in rail.state
    assert rail.state["corpus_fields"] == ["kept"]
    assert controls._SET_ASIDE_KEY not in rail.state


@pytest.mark.timeout(180)
def test_previous_dataset_hover_events_do_not_replace_the_current_selection():
    from streamlit.proto.WidgetStates_pb2 import WidgetStates

    from scanpath_studio.figures.code_snippet import SNIPPET_STATE_KEY

    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["_datasets"] = {"Other": _other_study()}
    at.session_state["plot_menu_hover"] = True
    at.run()

    def picker(kind):
        return next(w for w in at.multiselect if w.label == f"Fields on a {kind}")

    picker("word").set_value(["line_idx"])
    picker("fixation").set_value(["trial_id"]).run()
    old = [picker(kind)._widget_state for kind in ("word", "fixation")]
    _switch(at, "Other")
    words, fixations = ["word_id", "text"], ["duration_ms", "word_id"]
    picker("word").set_value(words)
    picker("fixation").set_value(fixations).run()
    _switch(at, "Bundled demo")
    ids = {event.id for event in old}
    others = [w for w in at._tree.get_widget_states().widgets if w.id not in ids]
    at._run(WidgetStates(widgets=[*others, *old]))
    settings = at.session_state[SNIPPET_STATE_KEY].settings
    assert picker("word").value == settings["word_hover_fields"] == words
    assert picker("fixation").value == settings["fixation_hover_fields"] == fixations
