"""The add-dataset wizard scales gaze positions recorded as fractions of the
screen to the *Recording setup* screen, and asks for the real resolution
when word boxes in pixels must line up with them."""

from __future__ import annotations

import pandas as pd
from streamlit.testing.v1 import AppTest

from scanpath_studio.ui import app, uploads, wizard
from tests.conftest import APP_SCRIPT, answer_setup_step, editor_key

_FIXATIONS = pd.DataFrame(
    {
        "MEDIA_NAME": ["page1"] * 3,
        "FPOGX": [0.25, 0.5, 0.75],
        "FPOGY": [0.5, 0.5, 0.5],
        "FPOGS": [0.0, 0.3, 0.6],
        "FPOGD": [0.2, 0.25, 0.2],
    }
)
_WORDS = pd.DataFrame(
    {
        "MEDIA_NAME": ["page1"] * 2,
        "word_id": [1, 2],
        "text": ["one", "two"],
        "x": [600, 1250],
        "y": [700, 700],
        "width": [80, 80],
        "height": [40, 40],
    }
)


def _wizard(monkeypatch, tables: dict[str, pd.DataFrame], **setup) -> AppTest:
    monkeypatch.setattr(
        uploads,
        "read_uploaded_frame",
        lambda **kw: tables.get(kw["state_prefix"], pd.DataFrame()),
    )
    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
    at.session_state["_show_upload_wizard"] = True
    at.session_state["setup_complete"] = False
    answer_setup_step(at, **setup)
    return _run(at)


def _run(at: AppTest) -> AppTest:
    at.run(timeout=60)
    assert not at.exception, f"Streamlit exceptions: {at.exception}"
    return at


def _finalize(at: AppTest) -> dict:
    next(b for b in at.button if b.key == "wizard_finalize").click()
    _run(at)
    return next(iter(at.session_state["_datasets"].values()))


def test_fixations_scale_to_the_assumed_screen(monkeypatch):
    at = _wizard(monkeypatch, {"col_map_fix": _FIXATIONS})
    notes = [w.value for w in at.warning if "fractions of the screen" in w.value]
    assert notes and "2560 × 1440 px screen" in notes[0]
    entry = _finalize(at)
    assert entry["fixations"]["x"].tolist() == [640, 1280, 1920]
    assert entry["schemas"]["fixations"]["screen_size"] == "2560x1440"
    assert entry["source_recipe"]["schemas"]["fixations"]["screen_size"] == (
        "2560x1440"
    )


def test_fixations_scale_to_the_entered_screen(monkeypatch):
    at = _wizard(monkeypatch, {"col_map_fix": _FIXATIONS}, screen=wizard._SCREEN_KNOW)
    for key, value in (
        ("wizard_setup_screen_w", 1920),
        ("wizard_setup_screen_h", 1080),
    ):
        next(n for n in at.number_input if n.key == editor_key(at, key)).set_value(
            value
        )
    _run(at)
    entry = _finalize(at)
    assert entry["fixations"]["x"].tolist() == [480, 960, 1440]
    assert entry["fixations"]["y"].tolist() == [540, 540, 540]


def test_word_boxes_in_pixels_need_the_real_screen(monkeypatch):
    tables = {"col_map_fix": _FIXATIONS, "col_map_words": _WORDS}
    at = _wizard(monkeypatch, tables)
    finalize = next(b for b in at.button if b.key == "wizard_finalize")
    assert finalize.disabled
    assert "word boxes are pixels" in str(finalize.help)
    at.session_state[wizard._SETUP_MODE_KEYS["screen"]] = wizard._SCREEN_KNOW
    _run(at)
    assert not next(b for b in at.button if b.key == "wizard_finalize").disabled


def test_pixel_fixations_get_no_screen_size(monkeypatch):
    pixels = _FIXATIONS.assign(FPOGX=[600.0, 900.0, 1200.0], FPOGY=700.0)
    pixels = pixels.rename(columns={"FPOGX": "x", "FPOGY": "y"})
    at = _wizard(monkeypatch, {"col_map_fix": pixels})
    entry = _finalize(at)
    assert "screen_size" not in entry["schemas"]["fixations"]
    assert entry["fixations"]["x"].tolist() == [600, 900, 1200]
