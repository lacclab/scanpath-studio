"""The Dundee conversion on a small made-up release in the real file layout.

No Dundee data is used: the corpus may not be redistributed. The files below
carry the release's quirks: a word holding a space and a row with an extra
number (French texts), a blink, an off-screen fixation, a blank row of NUL
bytes, a landing on the space before a word, a fixation naming a word of an
earlier screen, and the two code pages.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.dataio.data_health import check_data_health
from scanpath_studio.dataio.setup_file import read_setup_file

_SCRIPT = Path(__file__).parents[1] / "scripts" / "dundee_to_studio.py"
_HEADER = "WORD  TEXT  LINE  OLEN  WLEN  XPOS  WNUM  FDUR  OBLP  WDLP  LAUN  TXFR\r\n"
_NONE = -99


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("dundee_to_studio", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _word(word: str, *numbers: int) -> str:
    return f"{word:<35}" + "".join(f"{n:>5}" for n in numbers) + "\r\n"


def _event(word: str, *numbers: int) -> str:
    return f"{word:<20}" + "".join(f"{n:>6}" for n in numbers) + "\r\n"


def _off_word(kind: str, screen: int, duration: int) -> str:
    """A blink or off-screen row, which repeats the last fixation's lengths."""
    return _event(kind, screen, _NONE, 3, 3, _NONE, _NONE, duration, *[_NONE] * 4)


@pytest.fixture
def english(tmp_path) -> Path:
    # Screen 1: "The cat" / "sat."; screen 2: "Dogs".
    texts = [
        _word("The", 1, 1, 1, 1, 1, 0, 3, 3, 0, 0, 0, 1, 9),
        _word("cat", 1, 1, 1, 2, 2, 4, 3, 3, 0, 0, 0, 2, 1),
        _word("sat.", 1, 1, 2, 1, 3, 0, 4, 3, 1, 0, 1, 3, _NONE),
        _word("Dogs", 1, 2, 1, 1, 1, 0, 4, 4, 0, 0, 0, 4, 1),
    ]
    events = [
        _HEADER,
        _event("The", 1, 1, 3, 3, 1, 1, 200, 1, 1, 0, 9),
        _off_word("*Blink", 1, 90),
        _event("cat", 1, 1, 3, 3, 4, 2, 180, 0, 0, _NONE, 1),
        "\x00" * 20 + "".join(f"{0:>6}" for _ in range(11)) + "\r\n",
        _off_word("*Off-screen", 1, 150),
        _event("Dogs", 2, 1, 4, 4, 2, 4, 220, 2, 2, 0, 1),
        _event("sat.", 2, 2, 4, 3, 3, 3, 160, 3, 3, _NONE, _NONE),
    ]
    release = tmp_path / "english"
    (release / "items").mkdir(parents=True)
    (release / "items" / "tx01wrdp.dat").write_bytes("".join(texts).encode("cp437"))
    (release / "sa01ma1p.dat").write_bytes("".join(events).encode("cp437"))
    (release / "sb01ma1p.dat").write_bytes("".join(events[:2]).encode("cp437"))
    return release


def _load(out: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    return api.load_scanpath_data(
        out / "words.csv",
        out / "fixations.csv",
        setup_file=out / "setup.json",
        names="canonical",
    )


def test_the_words_keep_the_layout_the_texts_give(script, english, tmp_path):
    script.convert(english, tmp_path / "out")
    words, _ = _load(tmp_path / "out")
    words = words[words["participant_id"] == "sa"]
    assert list(words["text"]) == ["The", "cat", "sat.", "Dogs"]
    assert list(words["screen_id"]) == ["1", "1", "1", "2"]
    # In characters and lines: the first letter is one past the start column.
    assert list(words["x"] / script.CHAR_WIDTH) == [1, 5, 1, 1]
    assert list(words["width"] / script.CHAR_WIDTH) == [3, 3, 4, 4]
    assert list(words["y"] / script.LINE_HEIGHT) == [0, 0, 1, 0]
    # The release's -99 is a missing frequency, not a number.
    assert list(words["text_frequency"].isna()) == [False, False, True, False]


def test_the_fixations_land_on_the_letters_the_readings_give(
    script, english, tmp_path, capsys
):
    script.convert(english, tmp_path / "out")
    assert "1 fixations on an earlier" in capsys.readouterr().out
    words, fixations = _load(tmp_path / "out")
    sa = fixations[fixations["participant_id"] == "sa"]
    # The fixation off the text stays, with its time and without a place; the
    # one naming a word of an earlier screen is left out.
    assert list(sa["duration_ms"]) == [200, 180, 150, 220]
    assert list(sa["word"]) == ["The", "cat", "*Off-screen", "Dogs"]
    assert list(sa["x"].isna()) == [False, False, True, False]
    assert list(sa["word_id"].isna()) == [False, False, True, False]
    # A fixation is numbered by its row in the release's file.
    assert list(sa["fixation_id"]) == [1, 3, 5, 6]
    assert list(sa["blink_before"]) == [True, False, False, False]
    assert list(sa["blink_after"]) == [False, True, False, False]
    on_words = sa.dropna(subset=["word_id"]).merge(
        words, on=["participant_id", "trial_id", "word_id"], suffixes=("", "_word")
    )
    letter = (on_words["x"] - on_words["x_word"]) // script.CHAR_WIDTH + 1
    assert list(letter) == list(on_words["object_landing_letter"]) == [1, 0, 2]
    assert set(fixations["participant_id"]) == {"sa", "sb"}


def test_the_french_files_are_read_in_their_two_code_pages(script, tmp_path):
    release = tmp_path / "french"
    (release / "items").mkdir(parents=True)
    texts = [
        _word("année", 1, 1, 1, 1, 1, 0, 5, 5, 0, 0, 0, 1, 3),
        _word("prix ?", 1, 1, 1, 2, 2, 6, 6, 4, 9, 0, 2, 2, 1, 22),
    ]
    events = [
        _HEADER,
        _event("année", 1, 1, 5, 5, 3, 1, 230, 3, 3, 0, 3),
        _event("prix ?", 1, 1, 6, 4, 8, 2, 210, 2, 2, -5, 1),
    ]
    (release / "items" / "fr01wrdp.dat").write_bytes("".join(texts).encode("cp437"))
    (release / "sa01ma1p.dat").write_bytes("".join(events).encode("latin-1"))
    script.convert(release, tmp_path / "out")
    words, fixations = _load(tmp_path / "out")
    assert list(words["text"]) == ["année", "prix ?"]
    assert list(fixations["word"]) == ["année", "prix ?"]


def test_a_folder_without_the_release_says_so(script, tmp_path):
    with pytest.raises(SystemExit, match="wrdp"):
        script.convert(tmp_path, tmp_path / "out")


def test_a_reading_without_its_text_is_refused(script, english, tmp_path):
    (english / "sa01ma1p.dat").rename(english / "sa02ma1p.dat")
    with pytest.raises(SystemExit, match="4 fixated words are not in the texts"):
        script.convert(english, tmp_path / "out")


def test_the_setup_states_the_drawing_grid_as_a_choice(script):
    recording = read_setup_file(script.SETUP).recording
    assert recording is not None
    assert recording.screen_provenance == "assumed"
    assert recording.px_per_degree is None


def test_the_converted_tables_pass_the_data_checks(script, english, tmp_path):
    script.convert(english, tmp_path / "out")
    found = {f.check: f.rows for f in check_data_health(*_load(tmp_path / "out"))}
    assert found == {"fixation_position": 1}  # the fixation off the text


def _apply_dundee_setup_app():
    """The import screen's *Start from → A setup file*, on the Dundee setup."""
    import streamlit as st

    from scanpath_studio.ui import wizard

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
    assert at.session_state["col_map_words_word_id"] == "word_index"
    assert at.session_state["col_map_fix_word_id"] == "word_index"
    for prefix, kept in script.KEPT.items():
        assert at.session_state[f"wizard_keep_{prefix}"] == kept
    assert not set(script.KEPT["col_map_words"]) & set(script.WORD_FIELDS.values())
    assert not set(script.KEPT["col_map_fix"]) & set(script.FIX_FIELDS.values())
