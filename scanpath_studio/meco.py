"""MECO, the Multilingual Eye-movement Corpus: its loader, and what the app
says about it (`MECO`).

Siegelman et al. 2022, 2025 and Kuperman et al. 2023, 2025,
https://meco-read.com. Labs around the world recorded readers of their own
language reading twelve encyclopedic texts (L1), and readers of English as a
second language reading twelve English texts (L2), in two waves. Each wave is
published on OSF as popEye reports in R data files: a fixation report (one row
per fixation, with its screen position and the letter, word and line it was
assigned to) and a word report.

The release ships no word positions, so the word boxes are rebuilt from the
fixation report (`_meco_word_boxes`): popEye assigns each fixation to the letter
whose cell holds its corrected x, so the fixations on one letter, across all of
a lab's readers, bound that letter's cell. Most labs used a fixed-width font,
whose letter grid these bounds give to the pixel (`_meco_letter_grids`); in the
others the cells are measured line by line. The *reconstructed images* the
release has of L1 wave 2's texts are not the screens shown: their scale and
margins differ from the recorded positions.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from . import atomic_write, progress
from .citation import CorpusCitation
from .corpus_spec import (
    CorpusFamily,
    LoaderOption,
    NamedReadings,
    PublicCorpus,
    PublicDataset,
)
from .datasets import OsfFile, fetch_to_file

if TYPE_CHECKING:
    from .api import ScanpathData

#: The screen MECO's figures are drawn on. MECO's reports do not record each
#: lab's monitor; almost every lab laid its texts out to x = 1800 px, all of
#: them fit 1920 px × 1080 px, and a few fixations far off the screen (past
#: 3000 px) would otherwise set an estimated canvas.
MECO_CANVAS = (1920, 1080)


@dataclass(frozen=True)
class MecoRelease:
    """One MECO release: a reader group and wave, and its two pinned OSF reports."""

    label: str
    fixations: OsfFile
    fixations_file: str
    words: OsfFile
    words_file: str


#: L1 is release 2.1 of OSF project 3527a, L2 release 2.2 of q9h43, the latest
#: of each. One file version each (OSF ids are the files' storage paths).
MECO_RELEASES: dict[str, MecoRelease] = {
    "l1_wave1": MecoRelease(
        "L1 · Wave 1",
        OsfFile("6996d73200304e86926568cf", 1, 29_635_196),
        "joint_l1_fixation_report_2.1.rda",
        OsfFile("6996d71d00304e86926568b7", 1, 8_591_504),
        "joint_l1_data_trimmed_version2.1.rda",
    ),
    "l1_wave2": MecoRelease(
        "L1 · Wave 2",
        OsfFile("6996d9162f3ce6907e505d0d", 1, 52_051_800),
        "joint_fix_trimmed_l1_wave2_version2.1.rda",
        OsfFile("6996d9113ccc685cd17b0813", 1, 9_766_092),
        "joint_data_trimmed_wave2_version2.1.rda",
    ),
    "l2_wave1": MecoRelease(
        "L2 · Wave 1",
        OsfFile("6996dc0e7c812d2f5a7b0844", 1, 32_816_760),
        "joint_l2_fixation_trimmed_report_2.2.rda",
        OsfFile("6996dc0aecb34f4a8b656644", 1, 6_352_908),
        "joint_data_l2_trimmed_version2.2.rda",
    ),
    "l2_wave2": MecoRelease(
        "L2 · Wave 2",
        OsfFile("6996dd587ea230b367655f0a", 1, 38_399_136),
        "joint_fix_trimmed_L2_wave2_version2.2.rda",
        OsfFile("6996dd567c812d2f5a7b09b9", 1, 7_358_216),
        "joint_data_trimmed_L2_wave2_version2.2.rda",
    ),
}

#: The tables a load builds from the R files, kept beside them so that only
#: the first load reads R data. Their file name stamps the build (this number,
#: changed with anything that changes the tables, and the package release) and
#: the reports' sizes and modification times, so a newer app or a replaced
#: report builds them again.
_MECO_TABLES_VERSION = 4

#: The fixation report's columns a load keeps, under their popEye names.
_MECO_FIXATION_COLUMNS = (
    "uniform_id",
    "lang",
    "itemid",
    "trialid",
    "fixid",
    "start",
    "stop",
    "dur",
    "xs",
    "ys",
    "xn",
    "yn",
    "ym",
    "type",
    "blink",
    "line",
    "line.let",
    "letternum",
    "letter",
    "ianum",
    "ia",
    "word.land",
    "sentnum",
)


def _meco_release(release: str) -> MecoRelease:
    if release not in MECO_RELEASES:
        raise ValueError(
            f"release must be one of {sorted(MECO_RELEASES)}, got {release!r}"
        )
    return MECO_RELEASES[release]


def _meco_table_path(root: Path, release: str, table: str) -> Path:
    import hashlib

    from . import __release__

    spec = _meco_release(release)
    stamp = [str(_MECO_TABLES_VERSION), __release__]
    for name in (spec.fixations_file, spec.words_file):
        info = (root / name).stat()
        stamp += [str(info.st_size), str(info.st_mtime_ns)]
    key = hashlib.sha1("|".join(stamp).encode(), usedforsecurity=False).hexdigest()
    return root / f"meco_{release}_{table}.{key[:12]}.parquet"


def _meco_built_tables(root: Path, release: str) -> list[Path]:
    """Every table ``release`` has built in ``root``, of any build."""
    return sorted(root.glob(f"meco_{release}_*.parquet"))


def meco_present(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,  # noqa: ARG001 — one of a dataset's options
) -> bool:
    """True when ``root`` holds both of ``release``'s OSF reports, which are
    published whole: the same two whatever ``labs`` are wanted."""
    spec = _meco_release(release)
    root = Path(root)
    return (root / spec.fixations_file).is_file() and (root / spec.words_file).is_file()


def meco_files(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,  # noqa: ARG001 — one of a dataset's options
) -> list[Path]:
    """``release``'s files that ``root`` holds now: the two reports
    :func:`download_meco` writes and the tables a load builds from them, of any
    build. Nothing else in the folder is MECO's to remove. Every lab's readers
    are in the same files, so ``labs`` changes nothing."""
    spec = _meco_release(release)
    root = Path(root)
    files = [
        path
        for name in (spec.fixations_file, spec.words_file)
        if (path := root / name).is_file()
    ]
    return files + _meco_built_tables(root, release)


def meco_download_bytes(releases: Iterable[str]) -> int:
    """What :func:`download_meco` fetches for ``releases``, in bytes."""
    return sum(
        spec.fixations.size + spec.words.size for spec in map(_meco_release, releases)
    )


def download_meco(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,  # noqa: ARG001 — one of a dataset's options
) -> Path:
    """Download ``release``'s fixation and word reports from OSF into ``root``.

    Skips a report already there, so it is safe to call again. Each file is
    pinned to one OSF version and its size, and a download of any other size is
    refused. The reports hold every lab, so ``labs`` changes nothing.
    """
    spec = _meco_release(release)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for pin, name, kind in (
        (spec.fixations, spec.fixations_file, "fixation report"),
        (spec.words, spec.words_file, "word report"),
    ):
        dest = root / name
        if dest.is_file():
            continue
        detail = f"MECO {spec.label} {kind}"
        print(f"Downloading {detail} from {pin.url} …")
        fetch_to_file(pin.url, dest, detail=detail, size=pin.size)
    return root


def _read_meco_rda(path: Path) -> pd.DataFrame:
    """The one data frame a MECO report saves."""
    from .rda import read_rda

    frames = [v for v in read_rda(path).values() if isinstance(v, pd.DataFrame)]
    if len(frames) != 1:
        raise ValueError(f"{path.name} does not hold one MECO table.")
    return frames[0]


# popEye counts Devanagari in letters as they are drawn, not code points: a
# consonant with its vowel signs and other marks is one letter, and so is a
# conjunct, consonants joined by a virama (प्र). Every other script it counts in
# code points. ``word.land`` and ``line.let`` are in these units.
_VIRAMA = "\u094d"
_ZERO_WIDTH_JOINERS = ("\u200c", "\u200d")


def _is_devanagari(char: str) -> bool:
    return "\u0900" <= char <= "\u097f" or "\ua8e0" <= char <= "\ua8ff"


def _is_devanagari_consonant(char: str) -> bool:
    return "\u0915" <= char <= "\u0939" or "\u0958" <= char <= "\u095f"


def meco_letter_count(word: str) -> int:
    """The letters of ``word`` as popEye counts them (see above)."""
    if not any(_is_devanagari(char) for char in word):
        return len(word)
    import unicodedata

    count = 0
    joining = False  # a virama ended the letter so far: a consonant joins it
    for char in word:
        mark = unicodedata.category(char).startswith("M")
        if count and (mark or char in _ZERO_WIDTH_JOINERS):
            if char == _VIRAMA:
                joining = True
            elif unicodedata.category(char) == "Mc" or char == "\u200c":
                joining = False
            continue
        if not (count and joining and _is_devanagari_consonant(char)):
            count += 1
        joining = False
    return count


def _meco_first_items(*reports: pd.DataFrame) -> pd.Series:
    """Each lab's first text number over all of ``reports``: wave 2's labs
    number their texts from 0, wave 1's from 1. Taken over both reports, so a
    text missing from one cannot shift the other's numbering."""
    items = pd.concat(
        [
            pd.DataFrame(
                {
                    "lang": report["lang"].astype(str),
                    "item": pd.to_numeric(report["itemid"], errors="coerce"),
                }
            )
            for report in reports
        ]
    )
    return items.groupby("lang")["item"].min()


def _meco_item(report: pd.DataFrame, first_items: pd.Series) -> pd.Series:
    """``report``'s text numbers, from 1 in every lab."""
    item = pd.to_numeric(report["itemid"], errors="coerce")
    first = report["lang"].astype(str).map(first_items)
    return (item - first + 1).astype("Int64")


def _meco_fixations(report: pd.DataFrame, first_items: pd.Series) -> pd.DataFrame:
    """The fixation report, cleaned and keyed.

    The text is ``itemid``, numbered 1–12 in every lab. MECO's readme says to
    use ``trialid``, but that is the text's position in the session, which
    moves for a reader who missed a text: keyed by it, one word slot holds
    different words for different readers, keyed by ``itemid`` none does.
    Some readers' rows appear twice, identical in every column, and are kept
    once; rows are not stored in time order, so each reading is sorted by
    ``fixid`` (``start`` agrees with it throughout).
    """
    kept = [c for c in _MECO_FIXATION_COLUMNS if c in report.columns]
    fixations = report[kept].drop_duplicates().copy()
    fixations = fixations.dropna(subset=["uniform_id", "lang", "itemid"])
    fixations["item"] = _meco_item(fixations, first_items)
    fixations["lang"] = fixations["lang"].astype(str)
    fixations["text_id"] = fixations["lang"] + "-" + fixations["item"].astype(str)
    # The reader and the text, in one column: a composite of the two would
    # escape the underscores in the reader's id.
    fixations["trial"] = (
        fixations["uniform_id"].astype(str) + "-" + fixations["item"].astype(str)
    )
    fixations = fixations.sort_values(
        ["uniform_id", "item", "fixid"], kind="stable"
    ).reset_index(drop=True)
    return fixations.drop(columns=[c for c in ("itemid", "trialid") if c in fixations])


def _group_modes(
    frame: pd.DataFrame, keys: list[str], columns: list[str]
) -> pd.DataFrame:
    """Each ``keys`` group's most common combination of ``columns`` (rows
    missing one left out), the first in sorted order on a tie."""
    counts = (
        frame.dropna(subset=columns)
        .groupby([*keys, *columns], sort=True, observed=True)
        .size()
        .rename("n")
        .reset_index()
        .sort_values("n", ascending=False, kind="stable")
        .drop_duplicates(keys)
    )
    return counts.set_index(keys)[columns]


def _group_mode(frame: pd.DataFrame, keys: list[str], column: str) -> pd.Series:
    """Each ``keys`` group's most common ``column`` value (`_group_modes`)."""
    return _group_modes(frame, keys, [column])[column]


def _meco_fixated_words(fixations: pd.DataFrame) -> pd.DataFrame:
    """One row per word some reader fixated: its line and first letter there.

    ``word.land`` is the letter of the word a fixation fell on, 1 for its first
    and 0 for the blank before it, so ``line.let - word.land + 1`` is where the
    word starts on its line. The readers agree on it for over 99% of words; the
    most common answer is kept. A Chinese word can start on one line and end on
    the next, where that sum is 0 or less: line and start are one answer.
    """
    on_letter = fixations[
        (fixations["type"] == "in")
        & fixations["ianum"].notna()
        & (pd.to_numeric(fixations["word.land"], errors="coerce") >= 1)
    ]
    starts = on_letter.assign(first=on_letter["line.let"] - on_letter["word.land"] + 1)
    key = ["text_id", "ianum"]
    return _group_modes(starts, key, ["line", "first"]).reset_index()


def _meco_letters_on_line(label: str, first: float, *, spaced: bool) -> int:
    """How many letters after a word's ``first`` its box runs, on its line.

    In a text written without spaces a blank in a label is no letter: it marks
    where the word breaks over two lines. A word boxed on the upper line stops
    there; on the lower one (``first`` below 1) it is counted from its start.
    """
    if spaced:
        return meco_letter_count(label)
    parts = label.split()
    return meco_letter_count(parts[0] if parts and first >= 1 else "".join(parts))


def _meco_word_list(
    fixations: pd.DataFrame, word_report: pd.DataFrame, first_items: pd.Series
) -> pd.DataFrame:
    """Every word of every text: its lab, text, number and label.

    The word report lists the words no reader fixated, which the fixation
    report cannot; labels come from the fixations where both have one.
    """
    labs = fixations.drop_duplicates("lang").set_index("lang")["text_id"]
    report = pd.DataFrame(
        {
            "lang": word_report["lang"].astype(str),
            "item": _meco_item(word_report, first_items),
            "ianum": pd.to_numeric(word_report["wordnum"], errors="coerce"),
            "ia": word_report["word"],
        }
    )
    report = report[report["lang"].isin(labs.index)].dropna(subset=["item", "ianum"])
    seen = fixations.dropna(subset=["ianum"])[["lang", "item", "ianum", "ia"]]
    words = pd.concat([seen, report], ignore_index=True)
    words = _group_mode(words, ["lang", "item", "ianum"], "ia").reset_index()
    words["text_id"] = words["lang"] + "-" + words["item"].astype(str)
    return words.sort_values(["text_id", "ianum"]).reset_index(drop=True)


def _meco_place_unfixated(words: pd.DataFrame, *, spaced: bool) -> pd.DataFrame:
    """Give the words no reader fixated a line and first letter.

    One sits after the word before it, a blank apart where the script has
    blanks, on that word's line — unless the next word is on a later line and
    leaves room before it, when it opens that line.
    """
    gap = 1 if spaced else 0
    lines = words["line"].to_numpy(dtype=float, copy=True)
    firsts = words["first"].to_numpy(dtype=float, copy=True)
    sizes = words["letters"].to_numpy(dtype=float)
    for i in map(int, np.flatnonzero(np.isnan(firsts))):
        before = i - 1 if i > 0 and not np.isnan(firsts[i - 1]) else None
        after = next(
            (j for j in range(i + 1, len(firsts)) if not np.isnan(firsts[j])), None
        )
        if after is not None and (before is None or lines[after] != lines[before]):
            room = firsts[after] - 1 - gap
            if before is None or room >= sizes[i]:
                lines[i], firsts[i] = lines[after], max(1.0, room - sizes[i] + 1)
                continue
        if before is not None:
            lines[i], firsts[i] = lines[before], firsts[before] + sizes[before] + gap
    return words.assign(line=lines, first=firsts)


def _meco_letter_edges(fixations: pd.DataFrame) -> pd.DataFrame:
    """Where each line's letter cells meet, as popEye drew them.

    The fixations on a letter, over all of a lab's readers, lie inside its
    cell, so two neighbouring letters' cells meet between the last fixation on
    the one and the first on the other. The line's first and last letters are
    left out: popEye gives them the fixations beyond the text's ends too.
    Returns one row per boundary: text, line, its place in letters (``2.5``
    between the second and third letter) and its x.
    """
    inside = fixations[(fixations["type"] == "in") & fixations["line.let"].notna()]
    cells = (
        inside.groupby(["text_id", "line", "line.let"])["xn"]
        .agg(["min", "max"])
        .reset_index()
        .sort_values(["text_id", "line", "line.let"])
    )
    per_line = cells.groupby(["text_id", "line"])["line.let"]
    cells = cells[
        (cells["line.let"] > per_line.transform("min"))
        & (cells["line.let"] < per_line.transform("max"))
    ]
    following = cells.groupby(["text_id", "line"]).shift(-1)
    adjacent = following["line.let"] == cells["line.let"] + 1
    rtl = following["min"] < cells["min"]
    edge = np.where(
        rtl,
        (cells["min"] + following["max"]) / 2,
        (cells["max"] + following["min"]) / 2,
    )
    return pd.DataFrame(
        {
            "text_id": cells["text_id"],
            "line": cells["line"],
            "at": cells["line.let"] + 0.5,
            "x": edge,
        }
    )[adjacent.to_numpy()]


def _meco_letter_grids(
    edges: pd.DataFrame, labs: pd.Series
) -> dict[str, tuple[float, float]]:
    """Each lab's letter grid, where it set its texts in a fixed-width font:
    the x its lines start at and a letter's width, negative right to left.

    ``labs`` gives each text's lab. popEye laid these texts out in whole pixels
    from one margin (x = 100 and 15 px a letter in most labs), so the measured
    letter boundaries give both numbers to a fraction of a pixel. A lab whose
    boundaries stray from its grid by half a letter used a proportional font,
    or a script whose letters differ in width, and has no grid.
    """
    grids = {}
    for lab, found in edges.groupby(edges["text_id"].map(labs)):
        line = found.groupby(["text_id", "line"])
        at = found["at"] - line["at"].transform("mean")
        spread = float((at**2).sum())
        if spread == 0:
            continue
        x = found["x"] - line["x"].transform("mean")
        width = round(float((at * x).sum()) / spread)
        starts = found["x"] - width * (found["at"] - 0.5)
        start = round(float(starts.median()))
        if (starts - start).abs().quantile(0.95) < abs(width) / 2:
            grids[str(lab)] = (float(start), float(width))
    return grids


def _meco_off_grid(edges: pd.DataFrame, grid: tuple[float, float]) -> bool:
    """Whether a line of a lab with a letter ``grid`` leaves it: a character
    narrower than the font's cell (the digits in a Chinese text) moves every
    letter after it. Boundaries off by half a letter over five in a row are
    such a shift, where one alone is a letter few readers fixated."""
    margin, width = grid
    on_line = edges.sort_values("at")
    off = on_line["x"] - (margin + width * (on_line["at"] - 0.5))
    return bool((off.rolling(5).median().abs() > abs(width) / 2).any())


def _meco_edge_x(edges: pd.DataFrame, at: np.ndarray) -> np.ndarray | None:
    """x of the letter boundaries ``at`` on one line, from that line's
    ``edges``: between two measured boundaries, on the line through them; past
    the ends, extended at the line's mean letter width."""
    if len(edges) < 2:
        return None
    measured_at = edges["at"].to_numpy(dtype=float)
    measured_x = edges["x"].to_numpy(dtype=float)
    order = np.argsort(measured_at)
    measured_at, measured_x = measured_at[order], measured_x[order]
    slope = np.polyfit(measured_at, measured_x, 1)[0]
    x = np.interp(at, measured_at, measured_x)
    x = np.where(at < measured_at[0], measured_x[0] + (at - measured_at[0]) * slope, x)
    return np.where(
        at > measured_at[-1], measured_x[-1] + (at - measured_at[-1]) * slope, x
    )


def _meco_word_boxes(
    fixations: pd.DataFrame, word_report: pd.DataFrame, first_items: pd.Series
) -> pd.DataFrame:
    """The Words table: every word of every text, with its rebuilt box.

    A word's box spans its letters' cells, from the edge before its first
    letter to the edge after its last, and its line's height: the distance
    between the text's lines, centered on the line's y (``ym``). The cells are
    the lab's letter grid (`_meco_letter_grids`). Without one, and on a line that
    leaves it, they are measured, and a word on a line too sparsely read has no
    box. A word split over two lines (Chinese) is boxed on the one with more of
    its fixations, around the letters it has there.
    """
    words = _meco_word_list(fixations, word_report, first_items)
    words = words.merge(
        _meco_fixated_words(fixations), on=["text_id", "ianum"], how="left"
    )
    spaced = fixations.groupby("text_id")["word.land"].agg(
        lambda s: bool((s == 0).any())
    )
    words["letters"] = [
        float(_meco_letters_on_line(label, first, spaced=bool(spaced.get(text))))
        for label, first, text in zip(words["ia"], words["first"], words["text_id"])
    ]
    words = pd.concat(
        [
            _meco_place_unfixated(
                group.reset_index(drop=True), spaced=bool(spaced.get(text))
            )
            for text, group in words.groupby("text_id", sort=False)
        ],
        ignore_index=True,
    )
    edges = _meco_letter_edges(fixations)
    left = np.full(len(words), np.nan)
    right = np.full(len(words), np.nan)
    by_line = dict(tuple(edges.groupby(["text_id", "line"])))
    labs = words.drop_duplicates("text_id").set_index("text_id")["lang"]
    grids = _meco_letter_grids(edges, labs)
    for key, rows in words.groupby(["text_id", "line"]).groups.items():
        first = words.loc[rows, "first"].to_numpy(dtype=float)
        last = first + words.loc[rows, "letters"].to_numpy(dtype=float) - 1
        first = np.maximum(first, 1)
        found = by_line.get(key)
        grid = grids.get(words.loc[rows[0], "lang"])
        start: np.ndarray | None
        end: np.ndarray | None
        if grid is not None and (found is None or not _meco_off_grid(found, grid)):
            margin, width = grid
            start, end = margin + width * (first - 1), margin + width * last
        elif found is not None:
            start = _meco_edge_x(found, first - 0.5)
            end = _meco_edge_x(found, last + 0.5)
        else:
            continue
        if start is None or end is None:
            continue
        index = words.index.get_indexer(rows)
        left[index], right[index] = np.minimum(start, end), np.maximum(start, end)
    words["left"], words["right"] = left, right
    line_y = _group_mode(fixations, ["text_id", "line"], "ym")
    words["ym"] = [
        line_y.get((t, ln), np.nan) for t, ln in zip(words["text_id"], words["line"])
    ]
    pitch = line_y.groupby(level="text_id").agg(
        lambda s: (
            float(np.median(np.diff(np.sort(s.unique()))))
            if s.nunique() > 1
            else np.nan
        )
    )
    half = words["text_id"].map(pitch) / 2
    words["top"], words["bottom"] = words["ym"] - half, words["ym"] + half
    words = words.dropna(subset=["left", "right", "top", "bottom"])
    columns = [
        "lang",
        "item",
        "text_id",
        "ianum",
        "ia",
        "line",
        "left",
        "right",
        "top",
        "bottom",
    ]
    return words[columns].reset_index(drop=True)


def _meco_build_tables(root: Path, release: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read ``release``'s R reports and build its Words and Fixations tables,
    saving them beside the reports for the next load."""
    spec = _meco_release(release)
    progress.report(0, 3, unit="steps", detail="Reading the MECO fixation report")
    report = _read_meco_rda(root / spec.fixations_file)
    progress.report(1, 3, unit="steps", detail="Reading the MECO word report")
    word_report = _read_meco_rda(root / spec.words_file)
    progress.report(2, 3, unit="steps", detail="Placing MECO's word boxes")
    first_items = _meco_first_items(report, word_report)
    fixations = _meco_fixations(report, first_items)
    words = _meco_word_boxes(fixations, word_report, first_items)
    paths = {t: _meco_table_path(root, release, t) for t in ("words", "fixations")}
    for stale in set(_meco_built_tables(root, release)) - set(paths.values()):
        with contextlib.suppress(OSError):
            stale.unlink(missing_ok=True)
    for table, frame in (("words", words), ("fixations", fixations)):
        with contextlib.suppress(OSError):  # A read-only folder still loads.
            atomic_write.replace_file(paths[table], frame.to_parquet)
    progress.report(3, 3, unit="steps")
    return words, fixations


def meco_raw_frames(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,
    download: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) MECO ``(words, fixations)`` frames.

    The same inputs as :func:`load_meco`, before schema normalization. The
    Words table has one row per word per text, with the rebuilt box; the
    Fixations table is popEye's fixation report, cleaned.
    """
    root = Path(root)
    if download:
        download_meco(root, release=release)
    if not meco_present(root, release=release):
        raise FileNotFoundError(
            f"MECO {_meco_release(release).label} is not in {root}: pass "
            "download=True, or put its OSF reports there."
        )
    paths = [_meco_table_path(root, release, t) for t in ("words", "fixations")]
    if not all(p.is_file() for p in paths):
        words, fixations = _meco_build_tables(root, release)
        return _meco_labs(words, labs), _meco_labs(fixations, labs)
    progress.report(0, 2, unit="tables", detail="Reading the MECO tables")
    filters = None
    if labs is not None:
        wanted = sorted({str(lab) for lab in labs})
        known = set(pd.read_parquet(paths[1], columns=["lang"])["lang"].unique())
        if unknown := sorted(set(wanted) - known):
            raise ValueError(f"Unknown MECO labs: {unknown}")
        filters = [("lang", "in", wanted)]
    words = pd.read_parquet(paths[0], filters=filters)
    progress.report(1, 2, unit="tables", detail="Reading the MECO tables")
    fixations = pd.read_parquet(paths[1], filters=filters)
    progress.report(2, 2, unit="tables")
    return words.reset_index(drop=True), fixations.reset_index(drop=True)


def _meco_labs(frame: pd.DataFrame, labs: Iterable[str] | None) -> pd.DataFrame:
    """``frame``'s rows from ``labs`` (every row when ``None``)."""
    if labs is None:
        return frame
    wanted = {str(lab) for lab in labs}
    if unknown := sorted(wanted - set(frame["lang"].unique())):
        raise ValueError(f"Unknown MECO labs: {unknown}")
    return frame[frame["lang"].isin(wanted)].reset_index(drop=True)


# A reading is one reader's reading of one text, so the fixations' Trial ID is
# the reader and the text; the word boxes stay keyed by text (a lab's own
# translation and layout), which both tables map as the Text ID.
MECO_WORD_SCHEMA = dict(
    participant=None,
    trial="text_id",
    text_id="text_id",
    word_id="ianum",
    text="ia",
    line="line",
    left="left",
    right="right",
    top="top",
    bottom="bottom",
)
MECO_FIX_SCHEMA = dict(
    participant="uniform_id",
    trial="trial",
    text_id="text_id",
    timestamp="start",
    duration="dur",
    x="xs",
    y="ys",
    fixation_id="fixid",
    word_id="ianum",
)


def load_meco(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,
    download: bool = False,
    names: str = "source",
) -> ScanpathData:
    """Load MECO, the Multilingual Eye-movement Corpus, ready to plot.

    A participant is MECO's ``uniform_id`` (``"du_1"``), its lab's code and a
    number. A text is one lab's version of one of the twelve texts,
    ``<lab>-<item>`` (``"du-1"``), and a trial is one reader's reading of one,
    ``<participant>-<item>`` (``"du_1-1"``). In the L1 datasets each lab reads
    the texts in its own language: texts 1, 3, 7, 11 and 12 are translations of
    shared English originals, the other seven were written locally on the same
    topics, so the same item number in two labs is only a matched text for
    those five. In the L2 datasets every lab reads the same English texts, each
    on its own screen.

    MECO publishes no word positions, so the word boxes are rebuilt from the
    letter popEye assigned each fixation to. Where a lab used a fixed-width font,
    they follow its letter grid; where letters differ in width (Korean, Hindi and
    Serbian texts, and the Serbian lab's English ones in L2 wave 2), they are
    estimates. L2 wave 2's ``ch_s`` report names no letters, so its texts have no
    boxes. Fixations are drawn where they were recorded (``xs``, ``ys``);
    popEye's drift-corrected positions are kept as ``xn`` and ``yn``.

    The app lists each language of an L1 release as a dataset of its own, which
    is that language's ``labs`` here.

    MECO does not record each lab's monitor. Pass ``canvas_size=MECO_CANVAS``
    (1920×1080 px, which every lab's text fits) to
    [`plot_scanpath`][scanpath_studio.api.plot_scanpath], as the app and
    ``render --meco`` do: estimated from the data, the canvas would stretch to
    the few fixations far off the screen.

    Args:
        root: The folder holding the release's OSF reports, or to download them
            into.
        release: ``"l1_wave1"``, ``"l1_wave2"``, ``"l2_wave1"`` or
            ``"l2_wave2"``.
        labs: Load only these labs (``["en", "he"]``), by the code in each
            participant's id.
        download: Fetch the two reports on first use, 30–60 MB.
        names: ``"source"`` for popEye's column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names.

    Examples:
        ```python
        import scanpath_studio as sps

        from scanpath_studio.meco import MECO_CANVAS

        words, fixations = sps.load_meco("data/MECO", labs=["en"], download=True)
        fig = sps.plot_scanpath(
            words, fixations, "en_1", "en_1-1", canvas_size=MECO_CANVAS
        )
        ```
    """
    words_raw, fixations_raw = meco_raw_frames(
        root, release=release, labs=labs, download=download
    )
    return normalize_meco(words_raw, fixations_raw, names=names)


def normalize_meco(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, *, names: str
) -> ScanpathData:
    from . import api

    return api.load_scanpath_data(
        words=words_raw,
        fixations=fixations_raw,
        word_schema=dict(MECO_WORD_SCHEMA),
        fix_schema=dict(MECO_FIX_SCHEMA),
        names=names,
    )


def _expected_files(
    release: str,
    labs: Iterable[str] | None = None,  # noqa: ARG001 — one of a dataset's options
) -> str:
    spec = MECO_RELEASES[release]
    return f"""\
**Expected files**: the two OSF reports of {spec.label}, directly in the folder
or fetched by **Download**. They hold every language of that wave, and all the
MECO datasets can share the folder. The first load builds the wave's tables from
them and saves them beside the reports, as `meco_{release}_*.parquet`:
```
<dir>/
├─ {spec.fixations_file}
└─ {spec.words_file}
```
"""


def _narrow(readings: NamedReadings) -> dict[str, Any]:
    """The labs of the readers named. A reader's id is their lab's code and a
    number (``hi_iitk_3``)."""
    labs = sorted({reader.rsplit("_", 1)[0] for reader in readings.participants})
    return {"labs": labs or None}


#: Each release's paper.
_CITATIONS = {
    "l1_wave1": CorpusCitation(
        key="siegelman2022meco",
        name="MECO",
        authors=(
            ("Noam", "Siegelman"),
            ("Sascha", "Schroeder"),
            ("Cengiz", "Acartürk"),
            ("Hee-Don", "Ahn"),
            ("Svetlana", "Alexeeva"),
            ("Simona", "Amenta"),
            ("Raymond", "Bertram"),
            ("Rolando", "Bonandrini"),
            ("Marc", "Brysbaert"),
            ("Daria", "Chernova"),
            ("Sara Maria", "Da Fonseca"),
            ("Nicolas", "Dirix"),
            ("Wouter", "Duyck"),
            ("Argyro", "Fella"),
            ("Ram", "Frost"),
            ("Carolina A.", "Gattei"),
            ("Areti", "Kalaitzi"),
            ("Nayoung", "Kwon"),
            ("Kaidi", "Lõo"),
            ("Marco", "Marelli"),
            ("Timothy C.", "Papadopoulos"),
            ("Athanassios", "Protopapas"),
            ("Satu", "Savo"),
            ("Diego E.", "Shalom"),
            ("Natalia", "Slioussar"),
            ("Roni", "Stein"),
            ("Longjiao", "Sui"),
            ("Analí", "Taboh"),
            ("Veronica", "Tønnesen"),
            ("Kerem Alp", "Usal"),
            ("Victor", "Kuperman"),
        ),
        title=(
            "Expanding horizons of cross-linguistic research on reading: The "
            "Multilingual Eye-movement Corpus (MECO)"
        ),
        year=2022,
        journal="Behavior Research Methods",
        volume=54,
        number=6,
        pages="2843--2863",
        doi="10.3758/s13428-021-01772-6",
    ),
    "l1_wave2": CorpusCitation(
        key="siegelman2025meco",
        name="MECO",
        authors=(
            ("Noam", "Siegelman"),
            ("Sascha", "Schroeder"),
            ("Yaqian Borogjoon", "Bao"),
            ("Cengiz", "Acartürk"),
            ("Niket", "Agrawal"),
            ("Lena S.", "Bolliger"),
            ("Jan", "Brasser"),
            ("César", "Campos-Rojas"),
            ("Denis", "Drieghe"),
            ("Dušica", "Filipović Đurđević"),
            ("Sofya", "Goldina"),
            ("Romualdo", "Ibáñez Orellana"),
            ("Lena A.", "Jäger"),
            ("Ómar I.", "Jóhannesson"),
            ("Anurag", "Khare"),
            ("Nik", "Kharlamov"),
            ("Hanne B. S.", "Knudsen"),
            ("Árni", "Kristjánsson"),
            ("Charlotte E.", "Lee"),
            ("Jun Ren", "Lee"),
            ("Marina P. T.", "Leite"),
            ("Simona", "Mancini"),
            ("Nataša", "Mihajlović"),
            ("Ksenija", "Mišić"),
            ("Miloslava", "Orekhova"),
            ("Olga", "Parshina"),
            ("Milica", "Popović Stijačić"),
            ("Athanassios", "Protopapas"),
            ("David R.", "Reich"),
            ("Anurag", "Rimzhim"),
            ("Rui", "Rothe-Neves"),
            ("Thais M. M.", "Sá"),
            ("Andrea", "Santana-Covarrubias"),
            ("Irina", "Sekerina"),
            ("Heida M.", "Sigurdardottir"),
            ("Anna", "Smirnova"),
            ("Priyanka", "Srivastava"),
            ("Elisangela N.", "Teixeira"),
            ("Ivana", "Ugrinic"),
            ("Kerem Alp", "Usal"),
            ("Karolina", "Vakulya"),
            ("Ark", "Verma"),
            ("João M. M.", "Vieira"),
            ("Denise H.", "Wu"),
            ("Jin", "Xue"),
            ("Sunčica", "Zdravković"),
            ("Junjing", "Zhuo"),
            ("Laoura", "Ziaka"),
            ("Victor", "Kuperman"),
        ),
        title=(
            "Wave 2 of the Multilingual Eye-Movement Corpus (MECO): New text "
            "reading data across languages"
        ),
        year=2025,
        journal="Scientific Data",
        volume=12,
        number=1,
        pages="1183",
        doi="10.1038/s41597-025-05453-3",
    ),
    "l2_wave1": CorpusCitation(
        key="kuperman2023meco",
        name="MECO",
        authors=(
            ("Victor", "Kuperman"),
            ("Noam", "Siegelman"),
            ("Sascha", "Schroeder"),
            ("Cengiz", "Acartürk"),
            ("Svetlana", "Alexeeva"),
            ("Simona", "Amenta"),
            ("Raymond", "Bertram"),
            ("Rolando", "Bonandrini"),
            ("Marc", "Brysbaert"),
            ("Daria", "Chernova"),
            ("Sara Maria", "Da Fonseca"),
            ("Nicolas", "Dirix"),
            ("Wouter", "Duyck"),
            ("Argyro", "Fella"),
            ("Ram", "Frost"),
            ("Carolina A.", "Gattei"),
            ("Areti", "Kalaitzi"),
            ("Kaidi", "Lõo"),
            ("Marco", "Marelli"),
            ("Kelly", "Nisbet"),
            ("Timothy C.", "Papadopoulos"),
            ("Athanassios", "Protopapas"),
            ("Satu", "Savo"),
            ("Diego E.", "Shalom"),
            ("Natalia", "Slioussar"),
            ("Roni", "Stein"),
            ("Longjiao", "Sui"),
            ("Analí", "Taboh"),
            ("Veronica", "Tønnesen"),
            ("Kerem Alp", "Usal"),
        ),
        title=(
            "Text reading in English as a second language: Evidence from the "
            "Multilingual Eye-Movements Corpus"
        ),
        year=2023,
        journal="Studies in Second Language Acquisition",
        volume=45,
        number=1,
        pages="3--37",
        doi="10.1017/S0272263121000954",
    ),
    "l2_wave2": CorpusCitation(
        key="kuperman2025meco",
        name="MECO",
        authors=(
            ("Victor", "Kuperman"),
            ("Sascha", "Schroeder"),
            ("Cengiz", "Acartürk"),
            ("Niket", "Agrawal"),
            ("Dominick M.", "Alexandre"),
            ("Lena S.", "Bolliger"),
            ("Jan", "Brasser"),
            ("César", "Campos-Rojas"),
            ("Denis", "Drieghe"),
            ("Dušica", "Filipović Đurđević"),
            ("Luiz Vinicius", "Gadelha de Freitas"),
            ("Sofya", "Goldina"),
            ("Romualdo", "Ibáñez Orellana"),
            ("Lena A.", "Jäger"),
            ("Ómar I.", "Jóhannesson"),
            ("Anurag", "Khare"),
            ("Nik", "Kharlamov"),
            ("Hanne B. S.", "Knudsen"),
            ("Árni", "Kristjánsson"),
            ("Charlotte E.", "Lee"),
            ("Jun Ren", "Lee"),
            ("Marina P. T.", "Leite"),
            ("Simona", "Mancini"),
            ("Nataša", "Mihajlović"),
            ("Ksenija", "Mišić"),
            ("Miloslava", "Orekhova"),
            ("Olga", "Parshina"),
            ("Milica", "Popović Stijačić"),
            ("Athanassios", "Protopapas"),
            ("David R.", "Reich"),
            ("Anurag", "Rimzhim"),
            ("Rui", "Rothe-Neves"),
            ("Thais M. M.", "Sá"),
            ("Andrea", "Santana Covarrubias"),
            ("Irina", "Sekerina"),
            ("Heida M.", "Sigurdardottir"),
            ("Anna", "Smirnova"),
            ("Priyanka", "Srivastava"),
            ("Elisangela N.", "Teixeira"),
            ("Ivana", "Ugrinic"),
            ("Kerem Alp", "Usal"),
            ("Karolina", "Vakulya"),
            ("João M. M.", "Vieira"),
            ("Ark", "Verma"),
            ("Denise H.", "Wu"),
            ("Jin", "Xue"),
            ("Sunčica", "Zdravković"),
            ("Junjing", "Zhuo"),
            ("Laoura", "Ziaka"),
            ("Noam", "Siegelman"),
        ),
        title=(
            "New data on text reading in English as a second language: The Wave 2 "
            "expansion of the Multilingual Eye-Movement Corpus (MECO)"
        ),
        year=2025,
        journal="Studies in Second Language Acquisition",
        volume=47,
        number=2,
        pages="677--695",
        doi="10.1017/S0272263125000105",
    ),
}

#: The languages of each L1 release, a dataset each, and the labs that read in
#: them, by the code in their readers' ids.
_L1_LANGUAGES: dict[str, dict[str, tuple[str, ...]]] = {
    "l1_wave1": {
        "Dutch": ("du",),
        "English": ("en",),
        "Estonian": ("ee",),
        "Finnish": ("fi",),
        "German": ("ge",),
        "Greek": ("gr",),
        "Hebrew": ("he",),
        "Italian": ("it",),
        "Korean": ("ko",),
        "Norwegian": ("no",),
        "Russian": ("ru",),
        "Spanish": ("sp",),
        "Turkish": ("tr",),
    },
    "l1_wave2": {
        "Basque": ("ba",),
        "Brazilian Portuguese": ("bp",),
        "Chinese (simplified)": ("ch_s",),
        "Chinese (traditional)": ("ch_t",),
        "Danish": ("da",),
        "English": ("en_uk",),
        "German": ("ge_po", "ge_zu"),
        "Hindi": ("hi_iiith", "hi_iitk"),
        "Icelandic": ("ic",),
        "Norwegian": ("no",),
        "Russian": ("ru_mo",),
        "Serbian": ("se",),
        "Spanish": ("sp_ch",),
        "Turkish": ("tr",),
    },
}

#: Each dataset's readers, texts, trials, words and fixations, counted from the
#: reports at the pinned OSF version through this app's own load.
_COUNTS: dict[str, tuple[int, int, int, int, int]] = {
    "l1_wave1_dutch": (45, 12, 363, 67595, 86241),
    "l1_wave1_english": (46, 12, 482, 84610, 97736),
    "l1_wave1_estonian": (52, 12, 462, 60130, 109063),
    "l1_wave1_finnish": (49, 12, 534, 66151, 105984),
    "l1_wave1_german": (45, 12, 447, 75631, 111555),
    "l1_wave1_greek": (45, 12, 355, 61578, 81401),
    "l1_wave1_hebrew": (47, 12, 406, 66381, 95429),
    "l1_wave1_italian": (54, 12, 491, 86960, 122451),
    "l1_wave1_korean": (32, 12, 238, 35548, 43713),
    "l1_wave1_norwegian": (42, 12, 359, 63291, 85241),
    "l1_wave1_russian": (46, 12, 447, 68331, 82222),
    "l1_wave1_spanish": (48, 12, 432, 87275, 118166),
    "l1_wave1_turkish": (29, 12, 224, 31944, 58333),
    "l1_wave2_basque": (39, 12, 466, 65910, 140498),
    "l1_wave2_brazilian_portuguese": (56, 12, 672, 123816, 159413),
    "l1_wave2_chinese_simplified": (39, 12, 325, 56461, 48580),
    "l1_wave2_chinese_traditional": (38, 12, 297, 51931, 56254),
    "l1_wave2_danish": (28, 12, 336, 57848, 93356),
    "l1_wave2_english": (50, 12, 598, 104974, 124991),
    "l1_wave2_german": (85, 24, 1020, 171530, 255822),
    "l1_wave2_hindi": (111, 24, 1332, 250860, 453803),
    "l1_wave2_icelandic": (45, 12, 539, 95445, 131700),
    "l1_wave2_norwegian": (19, 12, 227, 40129, 63313),
    "l1_wave2_russian": (40, 12, 480, 73240, 79856),
    "l1_wave2_serbian": (43, 12, 516, 82173, 101052),
    "l1_wave2_spanish": (45, 12, 540, 108540, 138024),
    "l1_wave2_turkish": (16, 12, 192, 27152, 39157),
    "l2_wave1": (542, 144, 6501, 898129, 1211338),
    "l2_wave2": (663, 192, 7755, 1022513, 1415138),
}

_GRID_NOTE = (
    "Word boxes are rebuilt, not recorded: MECO publishes no word positions. The "
    "text was in a fixed-width font, so boxes follow the letter grid that the "
    "fixation report's letters lie on, or the letters themselves on the odd line "
    "that leaves it."
)
_MEASURED_NOTE = (
    "Word boxes are estimates: MECO publishes no word positions, and this "
    "text's letters differ in width, so each box is placed from the letters its "
    "readers' fixations were assigned to."
)
_SCREEN_NOTE = (
    " Fixations are drawn where they were recorded, on a 1920 × 1080 px screen: "
    "the reports don't record each lab's monitor, and every lab's text fits "
    "that one."
)
#: The languages whose texts have no letter grid (`_meco_letter_grids`).
_NO_GRID = frozenset({"Hindi", "Korean", "Serbian"})


def _wave(release: str) -> str:
    """``Wave 1``, the part of a release's label its datasets' names end in."""
    return MECO_RELEASES[release].label.rpartition(" · ")[2]


def _dataset(
    release: str, name: str, variant: str, options: Mapping[str, Any]
) -> PublicDataset:
    """The dataset called ``name`` in its corpus (``Dutch · Wave 1``), with what
    every dataset of ``release`` shares."""
    spec = MECO_RELEASES[release]
    fields = ("Participants", "Texts", "Trials", "Words", "Fixations")
    return PublicDataset(
        choice=f"MECO — {name}",
        short=f"MECO · {name}",
        description="",
        options={"release": release, **options},
        variant=variant,
        variant_label=name,
        reading_note=_GRID_NOTE + _SCREEN_NOTE,
        published_counts=dict(zip(fields, _COUNTS[variant], strict=True)),
        published_counts_source=(
            "Counted from the OSF reports at the version this release pins, "
            "by this app's own load."
        ),
        download_size=meco_download_bytes([release]),
        download_name=f"MECO · {spec.label}",
        citation=_CITATIONS[release],
        citation_name=f"meco_{release}",
    )


def _l1_dataset(release: str, language: str, labs: tuple[str, ...]) -> PublicDataset:
    """One language of an L1 release."""
    key = re.sub(r"[^a-z]+", "_", language.lower()).strip("_")
    where = "one lab" if len(labs) == 1 else f"{len(labs)} labs"
    return replace(
        _dataset(
            release,
            f"{language} · {_wave(release)}",
            f"{release}_{key}",
            {"labs": list(labs)},
        ),
        language=f"{language} (L1)",
        reading_note=(_MEASURED_NOTE if language in _NO_GRID else _GRID_NOTE)
        + _SCREEN_NOTE,
        size=f"Native readers from {where}, from the OSF release",
        description=f"MECO, native {language} readers in {where}, each reading up "
        "to 12 encyclopedic texts: five are the same in every language, seven were "
        "written locally on the same topics.",
    )


def _l2_dataset(release: str, labs: int, *, exceptions: str = "") -> PublicDataset:
    """An L2 release, whole: every lab reads the same English texts.
    ``exceptions`` says which labs' word boxes differ from the others'."""
    dataset = _dataset(release, f"L2 English · {_wave(release)}", release, {})
    return replace(
        dataset,
        language="English (L2)",
        size=f"Second-language readers from {labs} labs, from the OSF release",
        description=f"MECO, readers of English as a second language in {labs} "
        "labs, all reading the same 12 English texts in the session where they "
        "also read MECO's texts in their own language.",
        reading_note=_GRID_NOTE + exceptions + _SCREEN_NOTE,
    )


#: By language, so that one read in both waves has its two datasets together.
_DATASETS = (
    *sorted(
        (
            _l1_dataset(release, language, labs)
            for release, languages in _L1_LANGUAGES.items()
            for language, labs in languages.items()
        ),
        key=lambda dataset: dataset.variant_label,
    ),
    _l2_dataset("l2_wave1", 12),
    _l2_dataset(
        "l2_wave2",
        16,
        exceptions=" The se lab's letters differ in width, so its boxes are "
        "estimates. The ch_s lab's report does not say which letter each fixation "
        "fell on, so its texts have no word boxes.",
    ),
)


MECO = PublicCorpus(
    key="meco",
    short="MECO",
    datasets=_DATASETS,
    family=CorpusFamily(
        name="MECO — Multilingual Eye-movement Corpus",
        variant_kind="language and wave",
        language="Multilingual",
        download_size=meco_download_bytes(MECO_RELEASES),
        published_counts_source=(
            "Trials, words and fixations add up the datasets' own counts. "
            "Readers and texts are not added up: the same texts recur across "
            "datasets, and a reader can be in more than one."
        ),
    ),
    link="https://meco-read.com",
    provides="Fixations with their recorded positions, and word boxes "
    "rebuilt from them. One dataset per language that native readers read (L1) "
    "and wave, and one per wave for readers of English as a second language (L2).",
    screen=MECO_CANVAS,
    screen_assumed=True,
    # The app's Trial ID is the headless one: reader + text.
    schemas=(MECO_WORD_SCHEMA, MECO_FIX_SCHEMA),
    folder="data/MECO",
    folder_help="The folder to download the MECO reports into. They stay "
    "there, so only the first load downloads them. All the MECO datasets "
    "can share it.",
    expected_files=_expected_files,
    cli_help="Load MECO, the Multilingual Eye-movement Corpus, from DIR, "
    "downloading the chosen release's two OSF reports (30-60 MB) on first "
    "use. A participant is MECO's uniform_id (e.g. en_1), a text one lab's "
    "rendering of one of the 12 texts (en-1), and a trial one participant "
    "reading one text, named <participant>-<item> (e.g. en_1-1). Choose the "
    "release with --meco-release and narrow it with --meco-lab.",
    options=(
        LoaderOption(
            keyword="release",
            flag="release",
            choices=tuple(MECO_RELEASES),
            default="l1_wave1",
            help="MECO reader group and wave for --meco: l1_wave1, l1_wave2, "
            "l2_wave1 or l2_wave2 (default: l1_wave1).",
        ),
        LoaderOption(
            keyword="labs",
            flag="lab",
            repeatable=True,
            help="Load only this lab of --meco, by the code its participant IDs "
            "start with (en, he, hi_iitk). Repeatable (default: every lab, or the "
            "lab of -p when one is given).",
        ),
    ),
    narrow=_narrow,
)
