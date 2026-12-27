"""The sample data's answer screens open on their original image."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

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
    at.session_state["_pending_source_choice"] = "builtin:example_study"
    _ran(at)
    assert at.session_state[IMAGE] is False
    assert at.session_state[WORDS] is True
