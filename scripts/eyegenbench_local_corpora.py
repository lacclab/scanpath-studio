#!/usr/bin/env python
"""Make local folders, with setup files, for EyeGenBench corpora with screen data.

Some corpora that EyeGenBench downloads record each fixation's screen position
and duration, and each word's box on the screen. EyeGenBench's processed tables
keep only which word a fixation landed on, so this script goes back to the
downloaded files (``code/data/<corpus>/downloads``, read-only) and writes one
folder per corpus:

    <out>/<corpus>/
    ├─ fixations.csv   one row per fixation, in the publisher's own columns
    ├─ words.csv       one row per word box, in the publisher's own columns
    ├─ setup.json      the column mapping and the published screen
    └─ README.md       where the files came from and what was changed

Open a folder in the app with ➕ Add dataset → *Start from → A setup file*
(pick ``setup.json``, then the two tables), or from the command line:

    scanpath-studio add Provo --words <out>/Provo/words.csv \\
        --fixations <out>/Provo/fixations.csv --setup-file <out>/Provo/setup.json

``--add`` does that for every corpus written. The tables are changed only where
the app cannot read them as published: several files are stacked into one (with
the file name kept as a column where it is the only record of the reader or
the text), a word box written as a coordinate range is split into its edges,
and a missing-value marker (``.``, ``-1000``) is left empty.

    export EYEGENBENCH_DIR=/path/to/EyeGenBench
    python scripts/eyegenbench_local_corpora.py --list
    python scripts/eyegenbench_local_corpora.py --all --out ~/eyegenbench-local
    python scripts/eyegenbench_local_corpora.py --corpus Provo --add
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import sys
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parents[1]))

from scanpath_studio import api

DEFAULT_OUT = Path.home() / "scanpath-studio-datasets" / "eyegenbench"


@dataclass(frozen=True)
class Screen:
    """A corpus' published display: its size in pixels and millimetres and the
    viewing distance."""

    width_px: int
    height_px: int
    width_mm: float
    distance_mm: float
    source: str

    def setup(self) -> dict[str, object]:
        """The setup file's ``experimental_setup`` section."""
        return {
            "canvas_width": self.width_px,
            "canvas_height": self.height_px,
            "monitor_width_mm": self.width_mm,
            "viewing_distance_mm": self.distance_mm,
            "viewing_distance_provenance": "measured",
            "provenance": {
                "screen": "measured",
                "geometry": "measured",
                "text": "assumed",
            },
        }


@dataclass(frozen=True)
class Corpus:
    """One corpus: the downloads it reads, how it builds the two tables, and
    the column mapping that loads them."""

    name: str
    needs: tuple[str, ...]
    build: Callable[[Path], tuple[pd.DataFrame, pd.DataFrame]]
    fixations: dict[str, str | list[str]]
    words: dict[str, str | list[str]]
    screen: Screen
    citation: str
    notes: tuple[str, ...] = field(default=())

    def setup(self) -> dict[str, object]:
        """The setup file, as the import screen's *Download setup file* writes it."""
        mapping: dict[str, object] = {
            f"col_map_fix_{key}": value for key, value in self.fixations.items()
        }
        mapping |= {f"col_map_words_{key}": value for key, value in self.words.items()}
        mapping["col_map_words_box_format"] = "Edges"
        return {
            "data_source": self.name,
            "column_mapping": mapping,
            "experimental_setup": self.screen.setup(),
        }


# -- reading the downloads -----------------------------------------------------


def _members(
    downloads: Path, archive: str, pattern: str
) -> Iterator[tuple[str, bytes]]:
    """Each file matching ``pattern`` (a regular expression on its base name)
    in the folder ``archive``, else in ``archive.zip``, as (base name, bytes),
    sorted by name."""
    folder = downloads / archive
    if folder.is_dir():
        for path in sorted(folder.rglob("*")):
            if path.is_file() and re.fullmatch(pattern, path.name):
                yield path.name, path.read_bytes()
        return
    with zipfile.ZipFile(downloads / f"{archive}.zip") as zipped:
        names = sorted(
            n
            for n in zipped.namelist()
            if not n.startswith("__MACOSX/") and re.fullmatch(pattern, Path(n).name)
        )
        for name in names:
            yield Path(name).name, zipped.read(name)


def _stack(
    downloads: Path,
    archive: str,
    pattern: str,
    from_name: dict[str, str],
    *,
    sep: str = ",",
    encoding: str = "utf-8",
) -> pd.DataFrame:
    """The matching files stacked into one table, each named group of
    ``pattern`` kept as the column ``from_name`` gives it."""
    frames = []
    for name, data in _members(downloads, archive, pattern):
        match = re.fullmatch(pattern, name)
        assert match is not None
        frame = pd.read_csv(io.BytesIO(data), sep=sep, encoding=encoding)
        for group, column in from_name.items():
            frame.insert(0, column, match.group(group))
        frames.append(frame)
    if not frames:
        raise FileNotFoundError(f"no file matching {pattern} in {downloads / archive}")
    return pd.concat(frames, ignore_index=True)


# -- the corpora ---------------------------------------------------------------

_PROVO_FIXATIONS = [
    "RECORDING_SESSION_LABEL",
    "TRIAL_INDEX",
    "trial",
    "CURRENT_FIX_INDEX",
    "CURRENT_FIX_START",
    "CURRENT_FIX_END",
    "CURRENT_FIX_DURATION",
    "CURRENT_FIX_X",
    "CURRENT_FIX_Y",
    "CURRENT_FIX_PUPIL",
    "CURRENT_FIX_BLINK_AROUND",
    "CURRENT_FIX_INTEREST_AREA_INDEX",
    "CURRENT_FIX_INTEREST_AREA_LABEL",
]
_PROVO_WORDS = [
    "Text_ID",
    "IA_ID",
    "IA_LABEL",
    "Word",
    "Word_Number",
    "Sentence_Number",
    "Word_In_Sentence_Number",
    "Word_Length",
    "Word_POS",
    "Word_Content_Or_Function",
    "OrthoMatchModel",
    "IA_LEFT",
    "IA_RIGHT",
    "IA_TOP",
    "IA_BOTTOM",
]


def build_provo(downloads: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Provo's fixation report, and its words' boxes from the interest-area
    report (one row per reader and word there; the boxes are the same for
    every reader, so one row per text and word is kept)."""
    fixations = pd.read_csv(
        downloads / "Provo_Corpus-Additional_Eyetracking_Data-Fixation_Report.csv",
        usecols=_PROVO_FIXATIONS,
        encoding="latin-1",
        na_values=["."],
        low_memory=False,
    )
    report = pd.read_csv(
        downloads / "Provo_Corpus-Eyetracking_Data.csv",
        usecols=_PROVO_WORDS,
        encoding="latin-1",
        low_memory=False,
    )
    words = (
        report.dropna(subset=["Text_ID", "IA_ID"])
        .drop_duplicates(["Text_ID", "IA_ID"])
        .sort_values(["Text_ID", "IA_ID"])[_PROVO_WORDS]
        .reset_index(drop=True)
    )
    words["IA_LABEL"] = words["IA_LABEL"].str.strip()
    return fixations, words


def build_emtec(downloads: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """EMTeC's corrected fixations, and one word-box file per generated text
    (``<model>_<decoding strategy>_<item>_coordinates.csv``)."""
    fixations = pd.read_csv(downloads / "fixations_corrected.csv", sep="\t")
    words = _stack(
        downloads,
        "unique_aois",
        r"(?P<model>[^_]+)_(?P<strategy>.+)_(?P<item>item\d+)_coordinates\.csv",
        {"item": "item_id", "strategy": "decoding_strategy", "model": "model"},
        sep="\t",
    )
    return fixations, words


def _range(column: pd.Series) -> pd.DataFrame:
    """A ``"(low, high)"`` column as two numbers."""
    pairs = column.map(ast.literal_eval)
    return pd.DataFrame(pairs.tolist(), index=column.index, dtype=float)


def build_colagaze(downloads: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """CoLAGaze's fixations (one ``reader<N>_<item>.justfix`` file per reading),
    and the word boxes of its two stimulus lists."""
    fixations = _stack(
        downloads,
        "fixations",
        r"reader\d+_\d+\.justfix",
        {},
        sep="\t",
        encoding="cp1252",
    )
    # The export repeats CURRENT_FIX_INDEX; pandas names the copy ".1".
    fixations = fixations.drop(columns="CURRENT_FIX_INDEX.1", errors="ignore")
    area = "CURRENT_FIX_INTEREST_AREA_INDEX"
    fixations[area] = fixations[area].mask(fixations[area] == -1000)
    words = pd.concat(
        [pd.read_csv(downloads / f"coordinates{n}.csv") for n in (1, 2)],
        ignore_index=True,
    )
    words = words.loc[:, ~words.columns.str.startswith("Unnamed")]
    words[["x_left", "x_right"]] = _range(words["x_coordinates_range"])
    words[["y_top", "y_bottom"]] = _range(words["y_coordinates_range"])
    return fixations, words


def _story_and_page(table: pd.DataFrame) -> None:
    """Split GGTG's stimulus name, ``<story>.text.<page>``, into a story (the
    trial) and its page (the screen)."""
    parts = table["stimulus"].str.extract(r"^(?P<story>.+)\.text\.(?P<page>\d+)$")
    table["story"] = parts["story"]
    table["page"] = pd.to_numeric(parts["page"])


def build_ggtg(downloads: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """GGTG's fixations (one file per reader), and the word boxes of the texts
    read (``<stimulus>.word.csv``; the question and answer screens' boxes are
    left out, since no fixation in the release is on them)."""
    fixations = _stack(
        downloads, "fixations", r"(?P<reader>P\d+)\.csv", {"reader": "participant"}
    )
    words = _stack(
        downloads,
        "aois",
        r"(?P<stimulus>.+\.text\.\d+)\.word\.csv",
        {"stimulus": "stimulus"},
    )
    for table in (fixations, words):
        _story_and_page(table)
    return fixations, words


CORPORA = {
    c.name: c
    for c in (
        Corpus(
            name="Provo",
            needs=(
                "Provo_Corpus-Additional_Eyetracking_Data-Fixation_Report.csv",
                "Provo_Corpus-Eyetracking_Data.csv",
            ),
            build=build_provo,
            fixations={
                "participant": ["RECORDING_SESSION_LABEL"],
                "trial": ["trial"],
                "text_id": ["trial"],
                "fixation_id": "CURRENT_FIX_INDEX",
                "timestamp": "CURRENT_FIX_START",
                "duration": "CURRENT_FIX_DURATION",
                "x": "CURRENT_FIX_X",
                "y": "CURRENT_FIX_Y",
                "word_id": "CURRENT_FIX_INTEREST_AREA_INDEX",
            },
            words={
                "trial": ["Text_ID"],
                "text_id": ["Text_ID"],
                "word_id": "IA_ID",
                "text": "IA_LABEL",
                "left": "IA_LEFT",
                "right": "IA_RIGHT",
                "top": "IA_TOP",
                "bottom": "IA_BOTTOM",
            },
            # The paper: 1600 x 900 px at 60 cm, 40 deg wide (2 * 600 * tan 20 deg).
            screen=Screen(
                1600, 900, 436.7, 600.0, "Luke & Christianson (2018), Apparatus"
            ),
            citation="Luke, S. G., & Christianson, K. (2018). The Provo Corpus: "
            "A large eye-tracking corpus with predictability norms. Behavior "
            "Research Methods, 50, 826-833. https://doi.org/10.3758/s13428-017-0908-4",
            notes=(
                "The fixation report's 194 columns are cut to the 13 about the "
                "fixation itself.",
                "Word boxes come from the interest-area report, one row per text "
                "and interest area.",
                "The fixation report's text number is its column `trial`.",
                "The words are shown by IA_LABEL (as on screen, with punctuation), "
                "its trailing space removed. `Word` is the norms' word, empty for "
                "each text's first word.",
            ),
        ),
        Corpus(
            name="EMTeC",
            needs=("fixations_corrected.csv", "unique_aois/"),
            build=build_emtec,
            fixations={
                "participant": ["subject_id"],
                "trial": ["item_id", "model", "decoding_strategy"],
                "text_id": ["item_id", "model", "decoding_strategy"],
                "fixation_id": "fixation_index",
                "duration": "fixation_duration",
                "x": "fix_mean_x",
                "y": "fix_mean_y",
                "word_id": "word_id",
            },
            words={
                "trial": ["item_id", "model", "decoding_strategy"],
                "text_id": ["item_id", "model", "decoding_strategy"],
                "word_id": "word_index",
                "text": "word",
                "left": "x_left",
                "right": "x_right",
                "top": "y_top",
                "bottom": "y_bottom",
            },
            screen=Screen(1280, 1024, 382.0, 600.0, "pymovements' EMTeC definition"),
            citation="Bolliger, L. S., Haller, P., Cretton, I. C. R., Reich, D. R., "
            "Kew, T., & Jäger, L. A. (2024). EMTeC: A corpus of eye movements on "
            "machine-generated texts. arXiv:2408.04289. "
            "https://arxiv.org/abs/2408.04289",
            notes=(
                "A text is an item generated by one model with one decoding "
                "strategy, so the text ID is those three columns together.",
                "The word boxes are stacked from `unique_aois/`, the model, "
                "strategy and item kept from each file's name.",
            ),
        ),
        Corpus(
            name="CoLAGaze",
            needs=("fixations/", "coordinates1.csv", "coordinates2.csv"),
            build=build_colagaze,
            fixations={
                "participant": ["RECORDING_SESSION_LABEL"],
                "trial": ["itemid"],
                "text_id": ["itemid"],
                "fixation_id": "CURRENT_FIX_INDEX",
                "timestamp": "onset",
                "duration": "CURRENT_FIX_DURATION",
                "x": "CURRENT_FIX_X",
                "y": "CURRENT_FIX_Y",
                "word_id": "CURRENT_FIX_INTEREST_AREA_INDEX",
            },
            words={
                "trial": ["item_id"],
                "text_id": ["item_id"],
                "word_id": "word_number",
                "text": "word",
                "left": "x_left",
                "right": "x_right",
                "top": "y_top",
                "bottom": "y_bottom",
            },
            screen=Screen(1280, 1024, 543.7, 600.0, "pymovements' CoLAGaze definition"),
            citation="Bondar, A., Reich, D. R., & Jäger, L. A. (2025). CoLAGaze: "
            "A corpus of eye movements for linguistic acceptability. Proceedings "
            "of the 2025 Symposium on Eye Tracking Research and Applications "
            "(ETRA '25). https://doi.org/10.1145/3715669.3723120",
            notes=(
                "The fixations are stacked from `fixations.zip`; the export's "
                "repeated CURRENT_FIX_INDEX column is dropped.",
                "An interest-area index of -1000 (no word) is left empty.",
                "The word boxes' `(low, high)` ranges are split into x_left / "
                "x_right and y_top / y_bottom.",
                "Coordinates are as published: the first word's box on a line, "
                "and some fixations, start left of the screen (x below 0).",
            ),
        ),
        Corpus(
            name="GGTG",
            needs=("fixations/", "aois/"),
            build=build_ggtg,
            fixations={
                "participant": ["participant"],
                "trial": ["story"],
                "text_id": ["story"],
                "screen_id": "page",
                "timestamp": "onset",
                "duration": "duration",
                "x": "location_x",
                "y": "location_y",
                "word_id": "aoi_index",
            },
            words={
                "trial": ["story"],
                "text_id": ["story"],
                "screen_id": "page",
                "word_id": "index",
                "text": "content",
                "line": "line",
                "left": "left",
                "right": "right",
                "top": "top",
                "bottom": "bottom",
            },
            screen=Screen(1100, 900, 312.0, 660.0, "pymovements' GGTG definition"),
            citation="Säuberli, A., Jepifanova, D., Frassinelli, D., & Plank, B. "
            "(2026). Controlling reading ease with gaze-guided text generation. "
            "Proceedings of EACL 2026 (Volume 1: Long Papers). "
            "https://aclanthology.org/2026.eacl-long.107/",
            notes=(
                "The fixations are stacked from `fixations.zip` "
                "(`cleaned-nogaps/P<N>.csv`), the reader kept from the file name.",
                "The word boxes are the texts' `<stimulus>.word.csv` files from "
                "`aois.zip`, the stimulus kept from the file name.",
            ),
        ),
    )
}


# -- writing a folder ----------------------------------------------------------


def downloads_of(root: Path, corpus: Corpus) -> Path:
    return root / "code" / "data" / corpus.name / "downloads"


def missing(root: Path, corpus: Corpus) -> list[str]:
    """The downloads ``corpus`` needs that are not there. A name ending in
    ``/`` is a folder, or the same folder zipped (``name.zip``)."""
    downloads = downloads_of(root, corpus)
    return [name for name in corpus.needs if not _present(downloads, name)]


def _present(downloads: Path, name: str) -> bool:
    if name.endswith("/"):
        folder = name.rstrip("/")
        return (downloads / folder).is_dir() or (downloads / f"{folder}.zip").is_file()
    return (downloads / name).is_file()


def _columns(value: str | list[str]) -> list[str]:
    return [value] if isinstance(value, str) else value


def readme(corpus: Corpus, fixations: pd.DataFrame, words: pd.DataFrame) -> str:
    readers = len(
        fixations[_columns(corpus.fixations["participant"])].drop_duplicates()
    )
    texts = len(fixations[_columns(corpus.fixations["text_id"])].drop_duplicates())
    screen = corpus.screen
    lines = [
        f"# {corpus.name}",
        "",
        f"{len(fixations):,} fixations by {readers:,} readers on {texts:,} texts; "
        f"{len(words):,} word boxes.",
        "",
        "Built by Scanpath Studio's `scripts/eyegenbench_local_corpora.py` from "
        "the publisher's files that EyeGenBench downloaded. Check the corpus' "
        "licence before sharing these files.",
        "",
        f"Screen: {screen.width_px}×{screen.height_px} px, {screen.width_mm:g} mm "
        f"wide, seen from {screen.distance_mm:g} mm ({screen.source}).",
        "",
        "Changes from the published files:",
        "",
        *(f"- {note}" for note in corpus.notes),
        "",
        f"Cite: {corpus.citation}",
        "",
    ]
    return "\n".join(lines)


def write_corpus(root: Path, corpus: Corpus, out: Path) -> dict[str, object]:
    """Write ``corpus``' folder under ``out`` and say what it holds."""
    fixations, words = corpus.build(downloads_of(root, corpus))
    folder = out / corpus.name
    folder.mkdir(parents=True, exist_ok=True)
    fixations.to_csv(folder / "fixations.csv", index=False)
    words.to_csv(folder / "words.csv", index=False)
    (folder / "setup.json").write_text(
        json.dumps(corpus.setup(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (folder / "README.md").write_text(
        readme(corpus, fixations, words), encoding="utf-8"
    )
    return {"corpus": corpus.name, "folder": folder, "fixations": len(fixations)}


def add_to_app(corpus: Corpus, folder: Path, name: str, *, replace: bool) -> str:
    """Add the written folder to the local app's dataset list."""
    return api.add_dataset(
        name,
        folder / "words.csv",
        folder / "fixations.csv",
        setup_file=folder / "setup.json",
        description=f"{corpus.name}, from the files EyeGenBench downloaded "
        f"({folder}). {corpus.citation}",
        select=False,
        replace=replace,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--eyegenbench",
        type=Path,
        default=os.environ.get("EYEGENBENCH_DIR"),
        help="The EyeGenBench folder, holding code/data. Default: $EYEGENBENCH_DIR.",
    )
    parser.add_argument("--corpus", action="append", default=[], choices=CORPORA)
    parser.add_argument("--all", action="store_true", help="Every corpus downloaded.")
    parser.add_argument("--list", action="store_true", help="List the corpora.")
    parser.add_argument(
        "--out", type=Path, default=DEFAULT_OUT, help=f"Default: {DEFAULT_OUT}."
    )
    parser.add_argument("--add", action="store_true", help="Add each to the local app.")
    parser.add_argument("--prefix", default="", help="Put before each dataset's name.")
    parser.add_argument(
        "--replace", action="store_true", help="Replace a dataset of the same name."
    )
    return parser


def _chosen(parser: argparse.ArgumentParser, args: argparse.Namespace) -> list[str]:
    """The corpora to write, refusing any that is not downloaded."""
    if args.eyegenbench is None:
        parser.error("say where EyeGenBench is: --eyegenbench (or $EYEGENBENCH_DIR)")
    if not (args.eyegenbench / "code" / "data").is_dir():
        parser.error(f"not an EyeGenBench folder (no code/data): {args.eyegenbench}")
    ready = [n for n, c in CORPORA.items() if not missing(args.eyegenbench, c)]
    if args.all and not ready:
        parser.error("no corpus is downloaded (see --list)")
    names = ready if args.all else args.corpus
    if not names:
        parser.error("choose --all or --corpus")
    unready = [n for n in names if n not in ready]
    if unready:
        parser.error(f"not downloaded: {', '.join(unready)} (see --list)")
    return names


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.list and args.eyegenbench is not None:
        for name, corpus in CORPORA.items():
            gone = missing(args.eyegenbench, corpus)
            print(f"{name}: {'ready' if not gone else 'missing ' + ', '.join(gone)}")
        return 0
    for name in _chosen(parser, args):
        result = write_corpus(args.eyegenbench, CORPORA[name], args.out)
        print(f"{name}: {result['fixations']:,} fixations → {result['folder']}")
        if not args.add:
            continue
        try:
            added = add_to_app(
                CORPORA[name], args.out / name, args.prefix + name, replace=args.replace
            )
        except api.StoredDatasetExistsError as exc:
            parser.error(f"{exc} The folder was written: {result['folder']}")
        print(f"  added to the app as {added!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
