"""The Dundee → app script on a small made-up release with the real file layout.

No Dundee data is used: the corpus may not be redistributed. The files below are
written in the release's formats, with its quirks: a word holding a space and a
row with an extra number (French word files), rows with no word, blinks and
off-screen fixations, a fixation tied to a word on another screen, and the two
code pages.
"""

from __future__ import annotations

import importlib.util
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio import persistence
from scanpath_studio.constants import DATASET_ALIASES_KEY
from scanpath_studio.experimental_setup import SetupSnapshot

_SCRIPT = Path(__file__).parents[1] / "scripts" / "dundee_to_studio.py"

_HEADER = (
    "WORD                  TEXT  LINE  OLEN  WLEN  XPOS  WNUM  FDUR  OBLP  WDLP  "
    "LAUN    TXFR"
)


@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("dundee_to_studio", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # Its dataclasses resolve the module by name while the module runs.
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def _word_line(word, text, screen, line, in_line, in_screen, start, olen, wlen,
               punct, before, after, index, freq, extra=""):  # fmt: skip
    numbers = (
        f"{text:>1}{screen:>3}{line:>2}{in_line:>4}{in_screen:>4}{start:>4}"
        f"{olen:>4}{wlen:>4}{punct:>4}{before:>4}{after:>4}{index:>6}{freq:>8}"
    )
    return f"{word:<36}{numbers}   {extra}\r\n"


def _event(word, screen, line, olen, wlen, xpos, wnum, dur, oblp, wdlp, laun, txfr):
    numbers = [screen, line, olen, wlen, xpos, wnum, dur, oblp, wdlp, laun, txfr]
    return f"{word:<20}" + "".join(f"{n:>6}" for n in numbers) + "\r\n"


def _english_words() -> str:
    # Screen 1: "The cat sat." / "None of"; screen 2: "Dogs bark".
    return "".join(
        [
            _word_line("The", 1, 1, 1, 1, 1, 0, 3, 3, 0, 0, 0, 1, 9),
            _word_line("cat", 1, 1, 1, 2, 2, 4, 3, 3, 0, 0, 0, 2, 1),
            _word_line("sat.", 1, 1, 1, 3, 3, 8, 4, 3, 1, 0, 1, 3, 1),
            _word_line("None", 1, 1, 2, 1, 4, 0, 4, 4, 0, 0, 0, 4, 1),
            _word_line("of", 1, 1, 2, 2, 5, 5, 2, 2, 0, 0, 0, 5, 7, extra="44"),
            _word_line("Dogs", 1, 2, 1, 1, 1, 0, 4, 4, 0, 0, 0, 6, 1),
            _word_line("bark", 1, 2, 1, 2, 2, 5, 4, 4, 0, 0, 0, 7, 1),
        ]
    )


def _english_reading() -> str:
    return "".join(
        [
            _HEADER + "\r\n",
            _event("The", 1, 1, 3, 3, 1, 1, 200, 1, 1, 0, 9),
            _event("*Blink", 1, -99, 3, 3, -99, -99, 90, -99, -99, -99, -99),
            _event("cat", 1, 1, 3, 3, 6, 2, 180, 2, 2, -5, 1),
            # Rows with no word: NUL bytes and zeros, or a duration and no position.
            "\x00" * 20 + "".join(f"{0:>6}" for _ in range(11)) + "\r\n",
            " " * 20
            + "".join(f"{n:>6}" for n in [1] + [0] * 5 + [96] + [0] * 4)
            + "\r\n",
            _event("None", 1, 2, 4, 4, 2, 4, 210, 2, 2, 9, 1),
            _event("*Off-screen", 1, -99, 4, 4, -99, -99, 150, -99, -99, -99, -99),
            _event("Dogs", 2, 1, 4, 4, 1, 6, 220, 1, 1, 0, 1),
            # Screen 2's line 1 ends at column 9: the release names screen 1's word.
            _event("sat.", 2, 1, 4, 3, 11, 3, 160, 3, 3, -10, 1),
        ]
    )


def _french_words() -> bytes:
    # "année là ;" — the word file's code page, and a space before the ";".
    lines = [
        _word_line("année", 1, 1, 1, 1, 1, 0, 5, 5, 0, 0, 0, 1, 3),
        _word_line("là ;", 1, 1, 1, 2, 2, 6, 4, 2, 3, 0, 2, 2, 5, extra="3"),
    ]
    return "".join(lines).encode("cp437")


def _french_reading() -> bytes:
    rows = [
        _HEADER + "\r\n",
        _event("année", 1, 1, 5, 5, 3, 1, 230, 3, 3, 0, 3),
        _event("là", 1, 1, 4, 2, 8, 2, 190, 2, 2, -5, 5),
    ]
    return "".join(rows).encode("latin-1")


@pytest.fixture
def release(tmp_path) -> Path:
    """The release as the zip unpacks it, both languages."""
    root = tmp_path / "v_27_oct_2004"
    files = {
        "english/items/tx01wrdp.dat": _english_words().encode("cp437"),
        "english/sa01ma1p.dat": _english_reading().encode("cp437"),
        "french/items/fr01wrdp.dat": _french_words(),
        "french/sa01ma1p.dat": _french_reading(),
        # What macOS adds to a zip it makes: never read.
        "__MACOSX/english/._sa01ma1p.dat": b"\x00\x05\x16\x07",
    }
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)
    return root


@pytest.fixture
def cache(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "state"
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    return root


def _tables(out: Path, language: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    return (
        pd.read_csv(out / language / "words.csv", keep_default_na=False),
        pd.read_csv(out / language / "fixations.csv", keep_default_na=False),
    )


def test_word_boxes_tile_each_line_on_the_character_grid(script, release, tmp_path):
    script.convert(release, tmp_path / "out", languages=["english"])
    words, _ = _tables(tmp_path / "out", "english")
    first_line = words[(words["screen"] == 1) & (words["line"] == 1)]
    # Each box spans the space before its word and the word with its punctuation.
    assert list(first_line["left"]) == [24.0, 72.0, 120.0]
    assert list(first_line["right"]) == [72.0, 120.0, 180.0]
    assert list(words["top"].drop_duplicates()) == [24.0, 64.0]
    assert (words["bottom"] - words["top"] == 40.0).all()
    # The extra number after a row is not a column.
    assert words.loc[words["word"] == "of", "corpus_frequency"].item() == 7


def test_fixations_keep_their_screen_and_the_word_only_where_it_is(
    script, release, tmp_path
):
    report = script.convert(release, tmp_path / "out", languages=["english"])
    _, fixations = _tables(tmp_path / "out", "english")
    assert list(fixations["fixated_word"]) == ["The", "cat", "None", "Dogs", "sat."]
    assert list(fixations["fixation_index"]) == [1, 2, 3, 4, 5]
    assert list(fixations["event_index"]) == [1, 3, 6, 8, 9]
    # The centre of the character column, on the centre of the line.
    assert (fixations.loc[0, "x"], fixations.loc[0, "y"]) == (42.0, 44.0)
    assert list(fixations["screen"]) == [1, 1, 1, 2, 2]
    # Screen 1's word, named on screen 2, is left blank; the release's index stays.
    assert list(fixations["word_index"]) == ["1", "2", "4", "6", ""]
    assert fixations["dundee_word_index"].iloc[-1] == 3
    assert report["english"]["left out"] == {
        "blinks": 1,
        "off-screen fixations": 1,
        "empty rows": 2,
        "other rows with no position": 0,
    }
    assert report["english"]["fixations with no word given"] == 0
    assert report["english"]["fixations whose word was left blank"] == 1


def test_each_language_reads_its_own_code_pages(script, release, tmp_path):
    script.convert(release, tmp_path / "out")
    words, fixations = _tables(tmp_path / "out", "french")
    assert list(words["word"]) == ["année", "là ;"]
    assert list(fixations["fixated_word"]) == ["année", "là"]
    assert list(fixations["word_index"]) == [1, 2]


def test_a_zip_reads_as_its_folder(script, release, tmp_path):
    archive = tmp_path / "Dundee.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for path in sorted(release.rglob("*")):
            if path.is_file():
                zipped.write(path, path.relative_to(release.parent))
    script.convert(release, tmp_path / "from-folder")
    script.convert(archive, tmp_path / "from-zip")
    for language in ("english", "french"):
        for table in ("words.csv", "fixations.csv"):
            assert (tmp_path / "from-folder" / language / table).read_bytes() == (
                tmp_path / "from-zip" / language / table
            ).read_bytes()


def test_reading_files_away_from_their_texts_find_their_language(
    script, release, tmp_path
):
    """Readings unpacked into a folder of their own, as the zip's English ones
    often are, still go with their texts: reader codes repeat across languages."""
    (release / "eye-tracking").mkdir()
    (release / "english" / "sa01ma1p.dat").rename(
        release / "eye-tracking" / "sa01ma1p.dat"
    )
    (release / "english" / "items").rename(release / "texts")
    report = script.convert(release, tmp_path / "out")
    assert report["english"]["fixations"] == 5
    assert report["french"]["fixations"] == 2


def test_added_datasets_open_as_multi_screen_readings(script, release, tmp_path, cache):
    report = script.convert(release, tmp_path / "out", add=True)
    assert {entry["dataset"] for entry in report.values()} == {
        "Dundee (English)",
        "Dundee (French)",
    }
    session: dict = {}
    assert persistence.restore_state(session, cache)
    aliases = session.get(DATASET_ALIASES_KEY) or {}
    by_name = {aliases.get(token, token): token for token in session["_datasets"]}
    entry = session["_datasets"][by_name["Dundee (English)"]]
    words, fixations = entry["words"], entry["fixations"]
    # Every reading gets its text's boxes, screen by screen.
    assert set(words["participant_id"]) == {"sa"}
    assert set(words["screen_id"]) == {"1", "2"}
    assert "None" in set(words["text"])
    assert len(fixations) == 5
    assert fixations["word_id"].isna().sum() == 1
    assert SetupSnapshot.from_dict(entry["setup"]).canvas == script.Grid().canvas
