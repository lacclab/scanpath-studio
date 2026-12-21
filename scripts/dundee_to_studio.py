#!/usr/bin/env python
"""Convert a copy of the Dundee corpus' readings, once, into a table the app reads.

The release's reading files (``sa01ma1p.dat`` …) are aligned with spaces, which
the app does not read. This writes them as one ``fixations.csv``, with a
``setup.json`` that maps it, into OUT; open them with ➕ Add dataset → *Start
from → A setup file*, or
``scanpath-studio add NAME --fixations OUT/fixations.csv --setup-file OUT/setup.json``.

    python scripts/dundee_to_studio.py READINGS OUT [--french]

The release records which word each fixation landed on and the landing letter,
not screen coordinates or word boxes, so the readings are drawn on reading
charts, not over a stimulus. Blinks, off-screen fixations and blank rows are
left out. The columns keep the release's values under readable names.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

#: The reading files' header, renamed. TEXT there is the screen.
COLUMNS = {
    "WORD": "word",
    "TEXT": "screen",
    "LINE": "line",
    "OLEN": "object_length",
    "WLEN": "word_length",
    "XPOS": "character_column",
    "WNUM": "word_index",
    "FDUR": "duration_ms",
    "OBLP": "object_landing_letter",
    "WDLP": "word_landing_letter",
    "LAUN": "saccade_length_chars",
    "TXFR": "text_frequency",
}
MAPPING = {
    "col_map_fix_participant": "reader",
    "col_map_fix_trial": "text",
    "col_map_fix_text_id": "text",
    "col_map_fix_screen_id": "screen",
    "col_map_fix_duration": "duration_ms",
    "col_map_fix_fixation_id": "fixation_index",
    "col_map_fix_word_id": "word_index",
    "col_map_fix_landing_letter": "word_landing_letter",
}
#: The release's other columns stay in the fixations table, as they are.
KEPT = [c for c in COLUMNS.values() if c not in MAPPING.values()]
SETUP = {
    "column_mapping": MAPPING,
    "keep_and_filter": {"wizard_keep_by_table": {"col_map_fix": KEPT}},
}


def read_reading(path: Path, encoding: str) -> pd.DataFrame:
    """One reading's fixations, in order. A word can hold a space, so each row
    is split before its last 11 numbers; NUL bytes fill some blank rows."""
    lines = path.read_bytes().decode(encoding).replace("\x00", " ").split("\n")
    rows = [line.split() for line in lines[1:]]
    events = pd.DataFrame(
        [[" ".join(r[:-11]), *map(int, r[-11:])] for r in rows if r],
        columns=list(COLUMNS.values()),
    )
    events = events[~events["word"].isin(["", "*Blink", "*Off-screen"])]
    return events.assign(reader=path.name[:2], text=int(path.name[2:4]))


def convert(readings: Path, out: Path, *, french: bool = False) -> None:
    # The English files are in the IBM PC code page, the French ones in Latin-1.
    encoding = "latin-1" if french else "cp437"
    paths = sorted(readings.glob("s*ma1p.dat"))
    if not paths:
        raise SystemExit(f"No s??NNma1p.dat reading files in {readings}")
    fixations = pd.concat(read_reading(path, encoding) for path in paths)
    fixations["fixation_index"] = fixations.groupby(["reader", "text"]).cumcount() + 1
    out.mkdir(parents=True, exist_ok=True)
    fixations.to_csv(out / "fixations.csv", index=False)
    (out / "setup.json").write_text(json.dumps(SETUP, indent=2) + "\n")
    print(f"{len(fixations)} fixations written to {out}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("readings", type=Path, help="The folder of s??NNma1p.dat")
    parser.add_argument("out", type=Path)
    parser.add_argument("--french", action="store_true")
    args = parser.parse_args(argv)
    convert(args.readings, args.out, french=args.french)


if __name__ == "__main__":
    main()
