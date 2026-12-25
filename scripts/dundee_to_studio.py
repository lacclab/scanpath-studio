#!/usr/bin/env python
"""Convert your copy of the Dundee corpus, once, into tables the app reads.

    python scripts/dundee_to_studio.py RELEASE/english OUT

RELEASE/english (or RELEASE/french) holds one language's readings
(``sa01ma1p.dat`` …) and, in ``items/``, its texts (``tx01wrdp.dat`` …). OUT
gets ``words.csv``, ``fixations.csv`` and the ``setup.json`` that maps them; add
them with ➕ Add dataset → *Start from → A setup file*, or
``scanpath-studio add NAME --words OUT/words.csv --fixations OUT/fixations.csv
--setup-file OUT/setup.json``.

The release places words and fixations by line and character column. They are
drawn here on a grid of `CHAR_WIDTH` by `LINE_HEIGHT` pixels, sizes this script
chooses: they set how a reading looks, not its measures.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

CHAR_WIDTH, LINE_HEIGHT = 12, 48
CANVAS_COLUMNS, CANVAS_LINES = 85, 5
NOT_APPLICABLE = -99  # as the release writes it

#: The files' columns, as header lines. The word files have none of their own, and
#: their start column is the space before the word. The reading files' own is WORD
#: TEXT (the screen) LINE OLEN WLEN XPOS WNUM FDUR OBLP WDLP LAUN TXFR.
WORD_HEADER = (
    "word text screen line position_in_line position_in_screen start_column "
    "object_length word_length punctuation_code marks_before marks_after word_index "
    "text_frequency"
)
READING_HEADER = (
    "word screen line object_length word_length character_column word_index "
    "duration_ms object_landing_letter word_landing_letter saccade_length_chars "
    "text_frequency"
)
KEPT_FIXATION_COLUMNS = (
    "word line character_column object_landing_letter word_landing_letter "
    "saccade_length_chars blink_before blink_after"
)
#: Which column fills each of the app's fields, and the others to keep.
WORD_FIELDS = dict(trial="text", text_id="text", screen_id="screen", line="line")
WORD_FIELDS |= dict(word_id="word_index", text="word", x="x", y="y")
WORD_FIELDS |= dict(width="width", height="height")
FIX_FIELDS = dict(participant="reader", trial="text", text_id="text")
FIX_FIELDS |= dict(screen_id="screen", fixation_id="fixation_index")
FIX_FIELDS |= dict(duration="duration_ms", word_id="word_index", x="x", y="y")
KEPT = {
    "col_map_words": [
        column for column in WORD_HEADER.split() if column not in WORD_FIELDS.values()
    ],
    "col_map_fix": KEPT_FIXATION_COLUMNS.split(),
}
SETUP = {
    "column_mapping": {
        **{f"col_map_words_{field}": column for field, column in WORD_FIELDS.items()},
        **{f"col_map_fix_{field}": column for field, column in FIX_FIELDS.items()},
    },
    "keep_and_filter": {"wizard_keep_by_table": KEPT},
    "experimental_setup": {
        "canvas_width": CANVAS_COLUMNS * CHAR_WIDTH,
        "canvas_height": CANVAS_LINES * LINE_HEIGHT,
        "provenance": {"screen": "assumed", "geometry": "skipped", "text": "assumed"},
    },
}


def read_words(path: Path) -> pd.DataFrame:
    """One text's words, with their boxes: from the word's first character to
    its last. Some French rows end in an extra number, which is left out."""
    lines = path.read_bytes().decode("cp437").splitlines()
    rows = [[row[:35].strip(), *map(int, row[35:].split()[:13])] for row in lines]
    words = pd.DataFrame(rows, columns=WORD_HEADER.split())
    words = words.replace(NOT_APPLICABLE, pd.NA).convert_dtypes()
    return words.assign(
        x=(words["start_column"] + 1) * CHAR_WIDTH,
        y=(words["line"] - 1) * LINE_HEIGHT,
        width=words["object_length"] * CHAR_WIDTH,
        height=LINE_HEIGHT,
    )


def read_reading(path: Path, encoding: str) -> pd.DataFrame:
    """One reading's fixations, numbered by their row in the file. A blink is
    noted on the fixations before and after it; a fixation off the text keeps
    its duration and has no word or position."""
    # NUL bytes fill some blank rows, and a word can hold a space.
    lines = path.read_bytes().decode(encoding).replace("\x00", " ").split("\n")
    rows = [
        [number, " ".join(cells[:-11]), *map(int, cells[-11:])]
        for number, cells in enumerate(map(str.split, lines[1:]), start=1)
        if len(cells) > 11
    ]
    events = pd.DataFrame(rows, columns=["fixation_index", *READING_HEADER.split()])
    events = events.replace(NOT_APPLICABLE, pd.NA).convert_dtypes()
    blink = events["word"].eq("*Blink")
    return events.assign(
        reader=path.name[:2],
        text=int(path.name[2:4]),
        x=(events["character_column"] + 0.5) * CHAR_WIDTH,
        y=(events["line"] - 0.5) * LINE_HEIGHT,
        # Named as the app names them: "before" is a fixation a blink follows.
        blink_before=blink.shift(-1, fill_value=False),
        blink_after=blink.shift(1, fill_value=False),
    )[~blink]


def convert(release: Path, out: Path) -> None:
    texts = sorted(release.glob("items/[ft]*wrdp.dat"))
    readings = sorted(release.glob("s*ma1p.dat"))
    if not texts or not readings:
        raise SystemExit(
            f"No s*ma1p.dat readings or no items/*wrdp.dat texts in {release}"
        )
    words = pd.concat(map(read_words, texts))
    # Everything is in the IBM PC code page but the French readings, in Latin-1.
    encoding = "latin-1" if texts[0].name.startswith("fr") else "cp437"
    fixations = pd.concat(read_reading(path, encoding) for path in readings)
    # A few fixations name a word of an earlier screen. The release's own
    # word-order files (ma2p) leave them out, and so does this.
    on_word = fixations["word_index"].notna()
    screen_of = words.set_index(["text", "word_index"])["screen"]
    named = pd.MultiIndex.from_frame(fixations.loc[on_word, ["text", "word_index"]])
    if unknown := len(named.difference(screen_of.index)):
        raise SystemExit(f"{unknown} fixated words are not in the texts of {release}")
    earlier = on_word.copy()
    earlier[on_word] = (
        fixations.loc[on_word, "screen"].to_numpy() != screen_of[named].to_numpy()
    )
    fixations = fixations[~earlier]
    out.mkdir(parents=True, exist_ok=True)
    words.to_csv(out / "words.csv", index=False)
    columns = [*dict.fromkeys(FIX_FIELDS.values()), *KEPT["col_map_fix"]]
    fixations[columns].to_csv(out / "fixations.csv", index=False)
    (out / "setup.json").write_text(json.dumps(SETUP, indent=2) + "\n")
    print(
        f"{len(words)} words and {len(fixations)} fixations written to {out}; "
        f"{earlier.sum()} fixations on an earlier screen's word left out"
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("release", type=Path, help="One language's release folder")
    parser.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    convert(args.release, args.out)


if __name__ == "__main__":
    main()
