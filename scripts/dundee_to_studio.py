#!/usr/bin/env python
"""Add the Dundee eye-tracking corpus, from your own copy, to the app.

The Dundee corpus (Kennedy & Pynte, 2005) is shared by its authors on request
and may not be passed on, so the app never downloads it. Point this script at
the copy you were given: the release folder, a folder holding its files, or the
release ``.zip`` itself. It reads the release read-only, writes one Words table
and one Fixations table per language into ``--out``, and with ``--add`` saves
each language as a dataset with `api.add_dataset`, mapped, so a local
``scanpath-studio`` lists it (as ➕ Add dataset would).

What the release holds, and what the tables make of it:

- ``tx01wrdp.dat`` … ``tx20wrdp.dat`` (English) and ``fr01wrdp.dat`` …
  (French): every word of a text, its screen (up to 40 per text), line (up to 5
  per screen) and the character column it starts at on an 81-column line. The
  column is the space before the word, so a word's box spans that space and the
  word with its punctuation, and the boxes of a line tile it. One text is one
  trial; its screens are the trial's screens.
- ``sa01ma1p.dat`` …: one reader's reading of one text, one row per event in the
  order they happened: fixations, blinks and off-screen fixations. Each
  fixation gives its screen, line, character column and duration, and the word
  it landed on (its index in the text). The release records no screen pixels and
  no vertical position, so a fixation is drawn at the centre of the character it
  landed on, on its line's centre, over a grid of ``--char-width`` by
  ``--line-height`` pixels. Blinks and off-screen fixations have no position and
  are left out, as are rows with no word and only zeros; their counts are
  printed.

The word a fixation landed on is the release's own, except where that word is
not on the fixation's screen and line: the release then names a word from an
earlier screen (about 0.2 to 0.3% of the fixations in either language).
The fixation keeps its recorded screen and position, its word is left blank, and
``dundee_word_index`` keeps the index the release gave.

The release's other columns are kept under their own names: on the words, the
punctuation code, the characters before and after the word, its position on its
line and screen and its frequency in the corpus; on the fixations, the fixated
word as the release spells it, the landing letter in the word and in the object
(word with punctuation), its line, the length of the saccade that landed there
in characters, and the release's event number (blinks included). The app reads
the kept columns with the usual missing-value spellings, so a fixated word
spelled ``None`` or ``NA`` reads as blank there; ``dundee_word_index`` still
names it.

    python scripts/dundee_to_studio.py ~/data/Dundee --out ~/data/dundee-studio
    python scripts/dundee_to_studio.py Dundee.zip --out out --add
    python scripts/dundee_to_studio.py Dundee.zip --out out --add --language english
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parents[1]))

LANGUAGES = {"english": "tx", "french": "fr"}
NAMES = {"english": "Dundee (English)", "french": "Dundee (French)"}
#: The word files are in the IBM PC code page (the "ARTIST" code the release's
#: notes describe for French accents), and so are the English reading files; the
#: French reading files are in Latin-1 (``année`` is byte 0xE9 there, 0x82 in
#: their word files).
WORD_ENCODING = "cp437"
READING_ENCODINGS = {"english": "cp437", "french": "latin-1"}

_WORD_FILE = re.compile(r"^(tx|fr)(\d\d)wrdp\.dat$", re.IGNORECASE)
_READING_FILE = re.compile(r"^s([a-z])(\d\d)ma1p\.dat$", re.IGNORECASE)

#: The 13 numbers after the word in a word file, in the release's order.
WORD_NUMBERS = (
    "text",
    "screen",
    "line",
    "position_in_line",
    "position_in_screen",
    "start_column",
    "object_length",
    "word_length",
    "punctuation_code",
    "marks_before",
    "marks_after",
    "word_index",
    "corpus_frequency",
)
#: The 11 numbers after the word in a reading file (its header names them
#: TEXT LINE OLEN WLEN XPOS WNUM FDUR OBLP WDLP LAUN TXFR; TEXT is the screen).
READING_NUMBERS = (
    "screen",
    "line",
    "object_length",
    "word_length",
    "column",
    "word_index",
    "duration_ms",
    "object_landing_letter",
    "word_landing_letter",
    "saccade_length_chars",
    "text_frequency",
)
BLINK, OFF_SCREEN = "*Blink", "*Off-screen"
EMPTY = "empty row"
NO_POSITION = "no position"
_EMPTY_ROW_ZEROS = tuple(
    n for n in READING_NUMBERS if n not in ("screen", "saccade_length_chars")
)

WORD_SCHEMA = dict(
    participant=None,
    trial="text",
    text_id="text",
    screen_id="screen",
    word_id="word_index",
    text="word",
    line="line",
    left="left",
    right="right",
    top="top",
    bottom="bottom",
)
FIX_SCHEMA = dict(
    participant="reader",
    trial="text",
    text_id="text",
    screen_id="screen",
    duration="duration_ms",
    x="x",
    y="y",
    fixation_id="fixation_index",
    word_id="word_index",
)
KEEP_WORDS = [
    "position_in_line",
    "position_in_screen",
    "start_column",
    "object_length",
    "word_length",
    "punctuation_code",
    "marks_before",
    "marks_after",
    "corpus_frequency",
]
KEEP_FIXATIONS = [
    "fixated_word",
    "line",
    "column",
    "object_landing_letter",
    "word_landing_letter",
    "saccade_length_chars",
    "text_frequency",
    "dundee_word_index",
    "event_index",
]


@dataclass(frozen=True)
class Grid:
    """The pixel grid the character columns and lines are drawn on."""

    char_width: float = 12.0
    line_height: float = 40.0
    margin: float = 24.0
    columns: int = 84
    lines: int = 5

    @property
    def canvas(self) -> tuple[int, int]:
        return (
            round(2 * self.margin + self.columns * self.char_width),
            round(2 * self.margin + self.lines * self.line_height),
        )

    def column_left(self, column: pd.Series) -> pd.Series:
        return self.margin + column * self.char_width

    def line_top(self, line: pd.Series) -> pd.Series:
        return self.margin + (line - 1) * self.line_height


@dataclass
class Release:
    """The release's files by name: a folder (searched recursively) or a zip."""

    words: dict[tuple[str, int], Callable[[], bytes]] = field(default_factory=dict)
    readings: dict[Path, dict[tuple[str, int], Callable[[], bytes]]] = field(
        default_factory=dict
    )

    def add(self, path: Path, read: Callable[[], bytes]) -> None:
        if "__MACOSX" in path.parts or path.name.startswith("._"):
            return
        if m := _WORD_FILE.match(path.name):
            language = "english" if m.group(1).lower() == "tx" else "french"
            self.words[(language, int(m.group(2)))] = read
        elif m := _READING_FILE.match(path.name):
            key = ("s" + m.group(1).lower(), int(m.group(2)))
            self.readings.setdefault(path.parent, {})[key] = read


def open_release(source: Path) -> Release:
    release = Release()
    if source.is_file() and zipfile.is_zipfile(source):
        archive = zipfile.ZipFile(source)
        for name in archive.namelist():
            release.add(Path(name), lambda name=name: archive.read(name))
    elif source.is_dir():
        for path in sorted(source.rglob("*")):
            if path.is_file():
                release.add(path, path.read_bytes)
    else:
        raise SystemExit(f"{source} is neither a folder nor a zip file.")
    if not release.words or not release.readings:
        raise SystemExit(
            f"No Dundee files in {source}: expected tx01wrdp.dat … (or fr…) and "
            "sa01ma1p.dat …"
        )
    return release


def _ints(tokens: Iterable[str]) -> list[int] | None:
    try:
        return [int(token) for token in tokens]
    except ValueError:
        return None


def parse_word_line(line: str, text: int, row: int) -> list[object]:
    """One word file row: the word, then its 13 numbers.

    The word can hold a space (French puts one before ``;`` ``:`` ``?`` ``!``)
    and some rows carry an extra number after the 13, so the row is split where
    the numbers name this text and this row's place in it."""
    tokens = line.split()
    for split in range(1, len(tokens) - len(WORD_NUMBERS) + 1):
        numbers = _ints(tokens[split : split + len(WORD_NUMBERS)])
        if numbers and numbers[0] == text and numbers[11] == row:
            return [" ".join(tokens[:split]), *numbers]
    raise ValueError(f"text {text}, row {row}: can't read {line!r}")


def _lines(raw: bytes, encoding: str) -> list[str]:
    """A file's lines, split at line feeds only, since `str.splitlines` also
    breaks at characters a decoded byte can be (Latin-1's 0x85). NUL bytes, which
    fill the word of some empty reading rows, read as blanks."""
    return raw.decode(encoding).replace("\x00", " ").split("\n")


def read_words(raw: bytes, text: int) -> pd.DataFrame:
    rows = [
        parse_word_line(line, text, row)
        for row, line in enumerate(
            (line for line in _lines(raw, WORD_ENCODING) if line.strip()),
            start=1,
        )
    ]
    return pd.DataFrame(rows, columns=["word", *WORD_NUMBERS])


def read_reading(raw: bytes, encoding: str = "latin-1") -> pd.DataFrame:
    """One reading file's events, in order, header skipped."""
    rows = []
    for line in _lines(raw, encoding)[1:]:
        tokens = line.split()
        if not tokens:
            continue
        numbers = _ints(tokens[-len(READING_NUMBERS) :])
        if numbers is None or len(tokens) < len(READING_NUMBERS):
            raise ValueError(f"can't read {line!r}")
        rows.append([" ".join(tokens[: -len(READING_NUMBERS)]), *numbers])
    events = pd.DataFrame(rows, columns=["fixated_word", *READING_NUMBERS])
    events.insert(0, "event_index", range(1, len(events) + 1))
    return events


def word_table(release: Release, language: str, grid: Grid) -> pd.DataFrame:
    texts = sorted(t for lang, t in release.words if lang == language)
    words = pd.concat(
        [read_words(release.words[(language, t)](), t) for t in texts],
        ignore_index=True,
    )
    words["left"] = grid.column_left(words["start_column"])
    words["right"] = grid.column_left(
        words["start_column"] + words["object_length"] + 1
    )
    words["top"] = grid.line_top(words["line"])
    words["bottom"] = words["top"] + grid.line_height
    return words


def language_of(
    readings: dict[tuple[str, int], Callable[[], bytes]],
    words: dict[str, pd.DataFrame],
) -> str | None:
    """Which language's texts a folder of reading files was read from.

    Reader codes repeat across the two languages, so this compares one reading's
    fixated words with each language's text at the indices it names."""
    reader, text = min(readings)
    events = read_reading(readings[(reader, text)]())
    events = events[events["word_index"] > 0]
    best, best_share = None, 0.0
    for language, table in words.items():
        own = table[table["text"] == text].set_index("word_index")["word"]
        named = events["word_index"].map(own)
        share = sum(
            isinstance(word, str) and fixated in word
            for word, fixated in zip(named, events["fixated_word"], strict=True)
        ) / max(len(events), 1)
        if share > best_share:
            best, best_share = language, share
    return best if best_share > 0.5 else None


@dataclass
class Counts:
    events: Counter[str] = field(default_factory=Counter)


def fixation_table(
    readings: dict[tuple[str, int], Callable[[], bytes]],
    words: pd.DataFrame,
    grid: Grid,
    counts: Counts,
    encoding: str,
) -> pd.DataFrame:
    frames = []
    for (reader, text), read in sorted(readings.items()):
        events = read_reading(read(), encoding)
        kind = events["fixated_word"].where(
            events["fixated_word"].isin([BLINK, OFF_SCREEN]), "fixation"
        )
        # Some rows hold no word and, past their screen, only zeros (the saccade
        # length can be -99): no event.
        blank = events["fixated_word"] == ""
        if (events.loc[blank, list(_EMPTY_ROW_ZEROS)] != 0).any(axis=None):
            raise ValueError(f"{reader}{text:02}: a row with no word holds numbers")
        kind[blank] = EMPTY
        kind[(kind == "fixation") & ((events["line"] < 1) | (events["column"] < 0))] = (
            NO_POSITION
        )
        counts.events.update(kind)
        fixations = events[kind == "fixation"].copy()
        fixations.insert(0, "reader", reader)
        fixations.insert(1, "text", text)
        frames.append(fixations)
    fixations = pd.concat(frames, ignore_index=True)
    fixations["fixation_index"] = fixations.groupby(["reader", "text"]).cumcount() + 1
    fixations["x"] = grid.column_left(fixations["column"]) + grid.char_width / 2
    fixations["y"] = grid.line_top(fixations["line"]) + grid.line_height / 2

    # The release's word, kept only where it is on the fixation's screen and line.
    fixations["dundee_word_index"] = fixations["word_index"]
    place = words.set_index(["text", "word_index"])[["screen", "line"]]
    named = place.reindex(
        pd.MultiIndex.from_frame(fixations[["text", "word_index"]])
    ).to_numpy()
    on_screen = (named[:, 0] == fixations["screen"].to_numpy()) & (
        named[:, 1] == fixations["line"].to_numpy()
    )
    given = fixations["word_index"] > 0
    fixations["word_index"] = fixations["word_index"].where(on_screen).astype("Int64")
    counts.events["no word given"] += int((~given).sum())
    counts.events["word left blank"] += int((given & ~on_screen).sum())
    return fixations


def describe(language: str, words: pd.DataFrame, fixations: pd.DataFrame) -> str:
    return (
        f"The Dundee corpus, {language.title()} (Kennedy & Pynte, 2005): "
        f"{fixations['reader'].nunique()} readers, {words['text'].nunique()} texts, "
        f"{words['screen'].groupby(words['text']).nunique().sum()} screens. The "
        "release records character columns and lines, not pixels: words and "
        "fixations are drawn on a character grid, each fixation at the centre "
        "of the character it landed on."
    )


def convert(
    source: Path,
    out: Path,
    *,
    languages: Iterable[str] = LANGUAGES,
    grid: Grid | None = None,
    add: bool = False,
    select: bool = False,
) -> dict[str, dict[str, object]]:
    grid = grid or Grid()
    release = open_release(source)
    wanted = [
        language
        for language in languages
        if any(lang == language for lang, _ in release.words)
    ]
    words = {language: word_table(release, language, grid) for language in wanted}
    by_language: dict[str, dict[tuple[str, int], Callable[[], bytes]]] = {}
    for folder, readings in sorted(release.readings.items()):
        language = language_of(readings, words)
        if language is None:
            print(f"{folder}: reading files that match no text, left out")
            continue
        by_language.setdefault(language, {}).update(readings)

    report: dict[str, dict[str, object]] = {}
    for language in wanted:
        if language not in by_language:
            continue
        counts = Counts()
        fixations = fixation_table(
            by_language[language],
            words[language],
            grid,
            counts,
            READING_ENCODINGS[language],
        )
        folder = out / language
        folder.mkdir(parents=True, exist_ok=True)
        words_path, fixations_path = folder / "words.csv", folder / "fixations.csv"
        words[language].to_csv(words_path, index=False)
        fixations.to_csv(fixations_path, index=False)
        entry: dict[str, object] = {
            "words": len(words[language]),
            "fixations": len(fixations),
            "readers": fixations["reader"].nunique(),
            "texts": words[language]["text"].nunique(),
            "left out": {
                "blinks": counts.events[BLINK],
                "off-screen fixations": counts.events[OFF_SCREEN],
                "empty rows": counts.events[EMPTY],
                "other rows with no position": counts.events[NO_POSITION],
            },
            "fixations with no word given": counts.events["no word given"],
            "fixations whose word was left blank": counts.events["word left blank"],
            "folder": str(folder),
        }
        if add:
            from scanpath_studio import api

            entry["dataset"] = api.add_dataset(
                NAMES[language],
                words_path,
                fixations_path,
                word_schema=WORD_SCHEMA,
                fix_schema=FIX_SCHEMA,
                keep_columns=[*KEEP_WORDS, *KEEP_FIXATIONS],
                canvas_size=grid.canvas,
                description=describe(language, words[language], fixations),
                select=select and not any("dataset" in e for e in report.values()),
                replace=True,
            )
        report[language] = entry
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="The release folder or zip.")
    parser.add_argument("--out", type=Path, required=True, help="Where to write.")
    parser.add_argument(
        "--language", choices=sorted(LANGUAGES), action="append", default=[]
    )
    parser.add_argument("--add", action="store_true", help="Add to the app.")
    parser.add_argument(
        "--select", action="store_true", help="Open the first one added."
    )
    parser.add_argument("--char-width", type=float, default=Grid.char_width)
    parser.add_argument("--line-height", type=float, default=Grid.line_height)
    args = parser.parse_args(argv)
    if args.select and not args.add:
        parser.error("--select opens a dataset --add adds; give both")
    report = convert(
        args.source.expanduser(),
        args.out.expanduser(),
        languages=args.language or list(LANGUAGES),
        grid=Grid(char_width=args.char_width, line_height=args.line_height),
        add=args.add,
        select=args.select,
    )
    for language, entry in report.items():
        print(f"{language}:")
        for key, value in entry.items():
            print(f"  {key}: {value}")
    return 0 if report else 1


if __name__ == "__main__":
    raise SystemExit(main())
