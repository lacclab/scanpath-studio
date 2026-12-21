"""The Dundee conversion on a small made-up release in the real file layout.

No Dundee data is used: the corpus may not be redistributed. The reading file
below carries the release's quirks: blinks, an off-screen fixation, a blank row
of NUL bytes, a landing on the space before a word, and the code pages.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio import api

_SCRIPT = Path(__file__).parents[1] / "scripts" / "dundee_to_studio.py"
_HEADER = "WORD  TEXT  LINE  OLEN  WLEN  XPOS  WNUM  FDUR  OBLP  WDLP  LAUN  TXFR\r\n"


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("dundee_to_studio", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _event(word: str, *numbers: int) -> str:
    return f"{word:<20}" + "".join(f"{n:>6}" for n in numbers) + "\r\n"


def test_the_readings_load_with_their_setup_file(script, tmp_path):
    readings = tmp_path / "eye-tracking"
    readings.mkdir()
    events = [
        _HEADER,
        _event("The", 1, 1, 3, 3, 1, 1, 200, 1, 1, 0, 9),
        _event("*Blink", 1, -99, 3, 3, -99, -99, 90, -99, -99, -99, -99),
        _event("cat", 1, 1, 3, 3, 4, 2, 180, 0, 0, -3, 1),
        "\x00" * 20 + "".join(f"{0:>6}" for _ in range(11)) + "\r\n",
        _event("*Off-screen", 1, -99, 4, 4, -99, -99, 150, -99, -99, -99, -99),
        _event("Dogs", 2, 1, 4, 4, 1, 6, 220, 1, 1, 0, 1),
    ]
    (readings / "sa01ma1p.dat").write_bytes("".join(events).encode("cp437"))
    (readings / "sb01ma1p.dat").write_bytes("".join(events[:2]).encode("cp437"))
    out = tmp_path / "out"
    script.convert(readings, out)
    _, fixations = api.load_scanpath_data(
        None, out / "fixations.csv", setup_file=out / "setup.json", names="canonical"
    )
    sa = fixations[fixations["participant_id"] == "sa"]
    assert list(sa["word"]) == ["The", "cat", "Dogs"]
    assert list(sa["word_id"]) == [1, 2, 6]
    assert list(sa["duration_ms"]) == [200, 180, 220]
    assert list(sa["screen_id"]) == ["1", "1", "2"]
    assert set(fixations["participant_id"]) == {"sa", "sb"}


def test_french_readings_keep_their_accents(script, tmp_path):
    readings = tmp_path / "french"
    readings.mkdir()
    events = [_HEADER, _event("année", 1, 1, 5, 5, 3, 1, 230, 3, 3, 0, 3)]
    (readings / "sa01ma1p.dat").write_bytes("".join(events).encode("latin-1"))
    script.convert(readings, tmp_path / "out", french=True)
    assert list(pd.read_csv(tmp_path / "out" / "fixations.csv")["word"]) == ["année"]


def _apply_dundee_setup_app():
    """The import screen's *Start from → A setup file*, on the Dundee setup."""
    import streamlit as st

    from scanpath_studio import wizard

    if not st.session_state.get("_applied"):
        st.session_state["_applied"] = True
        config = st.session_state["_config"]
        wizard._apply_setup_config(config, source="setup.json", kind="file")


def test_the_import_screen_reads_the_same_setup(script):
    """The add screen takes the setup's mapping and kept fields, as the CLI and
    the API do; a kept field is never one the mapping already uses."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_apply_dundee_setup_app)
    at.session_state["_config"] = script.SETUP
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["col_map_fix_word_id"] == "word_index"
    kept = at.session_state["wizard_keep_col_map_fix"]
    assert kept == script.KEPT
    assert "word" in kept
    assert not set(kept) & set(script.MAPPING.values())
