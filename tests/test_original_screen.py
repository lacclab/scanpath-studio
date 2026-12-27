"""The sample data's answer screens open on their original image."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from tests import made_up_study
from tests.conftest import APP_SCRIPT, editor_key

IMAGE, WORDS = "global_show_stimulus_image", "global_show_word_labels"


def _open(**params: str) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["ui"] = "full"
    for key, value in params.items():
        at.query_params[key] = value
    return _ran(at)


def _ran(at: AppTest) -> AppTest:
    at.run()
    assert not at.exception, at.exception
    return at


def _step(at: AppTest, times: int = 1, *, back: bool = False) -> AppTest:
    key = f"single_screen_{'previous' if back else 'next'}"
    for _ in range(times):
        at.button(key=key).click()
        _ran(at)
    return at


def _stimulus(at: AppTest) -> tuple[str, bool, bool]:
    state = at.session_state
    return state["single_screen_id"], state[IMAGE], state[WORDS]


def test_the_answer_screens_show_the_original_image_and_the_others_do_not():
    at = _open(source="demo")
    assert _stimulus(at) == ("Paragraph", False, True)
    assert _stimulus(_step(at)) == ("Questions", False, True)
    assert _stimulus(_step(at)) == ("Answers", True, False)
    assert _stimulus(_step(at)) == ("QA", True, False)
    assert _stimulus(_step(at)) == ("Feedback", False, True)
    assert _stimulus(_step(at, back=True)) == ("QA", True, False)


def test_the_screen_menu_shows_the_original_image_too():
    at = _open(source="demo")
    at.selectbox(key=editor_key(at, "single_screen_id")).set_value("QA")
    assert _stimulus(_ran(at)) == ("QA", True, False)


def test_the_design_stays_highlighted_on_the_original_image():
    at = _open(source="demo")
    opened = at.session_state["_quick_view_selection"]
    _step(at, 3)
    assert at.session_state["_quick_view_selection"] == opened


def test_a_reader_who_turns_the_image_off_is_not_overruled():
    at = _step(_open(source="demo"), 3)
    at.session_state[IMAGE] = False
    at.session_state[WORDS] = True
    _ran(at)
    assert _stimulus(at) == ("QA", False, True)
    assert _stimulus(_step(at, back=True)) == ("Answers", False, True)


def test_a_link_to_an_answer_screen_keeps_its_own_settings():
    at = _open(source="demo", screen="QA")
    assert _stimulus(_ran(at)) == ("QA", False, True)


def test_leaving_the_sample_data_puts_the_drawn_words_back():
    at = _step(_open(source="demo"), 3)
    made_up_study.open_in(at, select=False)
    at.session_state["_pending_source_choice"] = made_up_study.NAME
    _ran(at)
    assert at.session_state[IMAGE] is False
    assert at.session_state[WORDS] is True


def test_redacted_text_never_brings_up_the_readable_image():
    at = _open(source="demo")
    at.session_state["global_redact_text"] = True
    _ran(at)
    assert _stimulus(_step(at, 2)) == ("Answers", False, True)


def test_redacting_the_text_takes_the_image_down():
    at = _step(_open(source="demo"), 3)
    at.session_state["global_redact_text"] = True
    assert _stimulus(_ran(at)) == ("QA", False, True)


def test_a_comparison_keeps_the_words_of_every_reading():
    at = _step(_open(source="demo"), 3)
    at.session_state["single_compare_toggle"] = True
    assert _stimulus(_ran(at)) == ("QA", False, True)
    assert _stimulus(_step(at, back=True)) == ("Answers", False, True)


def test_a_preset_saved_on_an_answer_screen_leaves_the_image_out():
    def save() -> None:
        import streamlit as st

        from scanpath_studio.ui import controls

        st.session_state.update(
            global_show_stimulus_image=True,
            global_show_word_labels=False,
            _original_screen_shown=True,
        )
        controls.save_design_preset("mine")

    at = AppTest.from_function(save).run()
    assert not at.exception, at.exception
    (saved,) = at.session_state["_design_presets"].values()
    assert (saved[IMAGE], saved[WORDS]) == (False, True)


def test_a_link_that_states_the_stimulus_does_not_resume_the_switch(monkeypatch):
    from types import SimpleNamespace

    from scanpath_studio.ui import url_state

    def held(**params: str) -> bool:
        monkeypatch.setattr(url_state, "st", SimpleNamespace(query_params=params))
        return "_original_screen_shown" in url_state.link_protected_keys()

    assert held(show_stimulus_image="1", show_labels="0")
    assert held(defaults="1")
    assert not held(source="demo")
    assert not held()


@pytest.mark.parametrize("setting", ["global_redact_text", "single_compare_toggle"])
def test_undo_gives_the_image_back_to_the_app(setting):
    at = _step(_open(source="demo"), 3)
    at.session_state[setting] = True
    assert _stimulus(_ran(at)) == ("QA", False, True)
    at.button(key="viz_undo").click()
    assert _stimulus(_ran(at)) == ("QA", True, False)
    assert _stimulus(_step(at)) == ("Feedback", False, True)


def test_undoing_a_comparison_on_another_screen_leaves_the_words_there():
    at = _step(_open(source="demo"), 3)
    at.session_state["single_compare_toggle"] = True
    _step(_ran(at), 3, back=True)
    at.button(key="viz_undo").click()
    assert _stimulus(_ran(at)) == ("Paragraph", False, True)


@pytest.mark.parametrize(
    ("config", "after"),
    [
        ({"annotations": []}, (False, True)),
        ({"layers": {"stimulus_image": True, "word_labels": False}}, (True, False)),
        ({"layers": {"stimulus_image": True}}, (True, True)),
    ],
)
def test_a_settings_file_takes_over_only_what_it_states(config, after):
    def restore(config: dict) -> None:
        import pandas as pd
        import streamlit as st

        from scanpath_studio.shared.constants import DEMO_CHOICE
        from scanpath_studio.ui import original_screen, url_state

        st.session_state["data_source_choice"] = DEMO_CHOICE
        original_screen.settle("QA")
        empty = pd.DataFrame()
        url_state._restore_plot_config(config, empty, empty)
        original_screen.settle("Paragraph")

    at = AppTest.from_function(restore, args=(config,)).run()
    assert not at.exception, at.exception
    assert (at.session_state[IMAGE], at.session_state[WORDS]) == after
