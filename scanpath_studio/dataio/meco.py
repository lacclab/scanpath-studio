"""MECO, the Multilingual Eye-movement Corpus: its loader, and what the app
says about it (`MECO`).

Kuperman et al. 2023, https://meco-read.com: MECO L2, wave 1. 542 readers in 12
labs read the same 12 English texts, in their second language everywhere but in
the English-speaking lab (``en``). OSF holds the data as popEye reports in R data
files. The fixation report has a row per fixation, with its screen position and
the word, line and letter it was assigned to; the word report has reading
measures for 4,765 of the 6,501 readings.

The release has no table of word positions, but the fixations settle them. popEye
laid each text out in a fixed-width font, letter by letter from one left margin,
and assigned each fixation to a line and to the letter whose cell holds its x, or
the nearest one for a fixation beyond the line's ends. ``line.let`` counts that
letter on its line, ``word.land`` in its word, and ``ym`` is the y of the line's
middle. Every word of every text was fixated by
some reader, and all readers of a lab agree on where it starts (`_meco_words`).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from ..shared import progress
from ..shared.citation import CorpusCitation
from .corpus_spec import PublicCorpus, PublicDataset
from .datasets import OsfFile, fetch_to_file

if TYPE_CHECKING:
    from ..api import ScanpathData

_MECO_FIXATIONS = "joint_l2_fixation_trimmed_report_2.2.rda"
_MECO_WORDS = "joint_data_l2_trimmed_version2.2.rda"
#: Release 2.2's reports, in OSF project q9h43. The ids are the files' storage
#: paths.
_MECO_REPORTS = {
    _MECO_FIXATIONS: OsfFile("6996dc0e7c812d2f5a7b0844", 1, 32_816_760),
    _MECO_WORDS: OsfFile("6996dc0aecb34f4a8b656644", 1, 6_352_908),
}

#: Every lab's monitor but the Russian one's, whose was 1600 × 1024 px
#: (supplement S3 of the paper).
MECO_MONITOR = (1920, 1080)

#: popEye's layout, in px: where a line starts, and the width of a letter.
_MECO_MARGIN = 100
_MECO_LETTER = 15
_MECO_LETTER_DUTCH = 16

#: The fixation report's columns a load reads, under their popEye names.
_MECO_FIXATION_COLUMNS = [
    "uniform_id",
    "lang",
    "itemid",
    "fixid",
    "start",
    "dur",
    "xs",
    "ys",
    "ym",
    "line",
    "line.let",
    "ianum",
    "ia",
    "word.land",
]


def meco_present(root: str | Path) -> bool:
    """True when ``root`` holds both of MECO's reports."""
    return len(meco_files(root)) == len(_MECO_REPORTS)


def meco_files(root: str | Path) -> list[Path]:
    """The files :func:`download_meco` writes that ``root`` holds now."""
    paths = (Path(root) / name for name in _MECO_REPORTS)
    return [path for path in paths if path.is_file()]


def download_meco(root: str | Path) -> Path:
    """Download MECO's fixation and word reports from OSF into ``root``.

    Skips a report already there, so it is safe to call again. Each file is
    pinned to one OSF version and its size, and a download of any other size is
    refused.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for name, pin in _MECO_REPORTS.items():
        if (root / name).is_file():
            continue
        print(f"Downloading MECO's {name} from {pin.url} …")
        fetch_to_file(pin.url, root / name, detail=f"MECO {name}", size=pin.size)
    return root


def _meco_fixations(report: pd.DataFrame) -> pd.DataFrame:
    """The fixation report, cleaned and keyed.

    The text is ``itemid``. MECO's readme says to use ``trialid``, but that is
    the text's position in the session, which moves for a reader who missed a
    text. Some readers' rows appear twice, identical in every column, and are
    kept once. Rows are not stored in time order, which ``fixid`` gives.
    """
    fixations = report[_MECO_FIXATION_COLUMNS].drop_duplicates()
    fixations = fixations.sort_values(["uniform_id", "itemid", "fixid"])
    item = fixations["itemid"].astype(int).astype(str)
    return fixations.assign(
        itemid=item,
        trial=fixations["uniform_id"] + "-" + item,
        ianum=fixations["ianum"].astype(int),
        line=fixations["line"].astype(int),
    ).reset_index(drop=True)


def _meco_words(fixations: pd.DataFrame) -> pd.DataFrame:
    """Every word of every reading, with its box, which is the same for all of a
    lab's readers of the text.

    A fixation on letter ``word.land`` of a word (0 is the blank before it) and
    letter ``line.let`` of its line puts the word's first letter at their
    difference. The box spans the cells of the word's letters and the height of
    one line.
    """
    lab_text = ["lang", "itemid"]
    on_letter = fixations[fixations["word.land"] >= 1]
    words = on_letter[[*lab_text, "ianum", "ia", "line", "ym"]].assign(
        before=on_letter["line.let"] - on_letter["word.land"]
    )
    words = words.drop_duplicates().sort_values([*lab_text, "ianum"])
    if words.duplicated([*lab_text, "ianum"]).any():
        raise ValueError(f"{_MECO_FIXATIONS} places a word at more than one position.")
    letter = words["lang"].map({"du": _MECO_LETTER_DUTCH}).fillna(_MECO_LETTER)
    left = _MECO_MARGIN + words["before"] * letter
    line_height = words.groupby(lab_text)["ym"].transform(
        lambda y: y.drop_duplicates().diff().median()
    )
    words = words.assign(
        left=left,
        right=left + words["ia"].str.len() * letter,
        top=words["ym"] - line_height / 2,
        bottom=words["ym"] + line_height / 2,
    )
    readings = fixations[[*lab_text, "uniform_id", "trial"]].drop_duplicates()
    return readings.merge(words, on=lab_text)


def _meco_measures(report: pd.DataFrame) -> pd.DataFrame:
    """The word report's reading measures, by reading and word.

    It leaves the measures of a word never fixated blank, also the two that are
    0 there. Its go-past time is 0 for a word skipped in the first pass and
    fixated later, which is no duration and is left blank. Some readers' rows
    appear twice, as in the fixation report.
    """
    words = report.drop_duplicates()
    item = words["itemid"].astype(int).astype(str)
    return words[list(_MECO_MEASURES.values())].assign(
        dur=words["dur"].fillna(0),
        nfix=words["nfix"].fillna(0),
        trial=words["uniform_id"] + "-" + item,
        ianum=words["wordnum"].astype(int),
        **{"firstrun.gopast": words["firstrun.gopast"].replace(0, np.nan)},
    )


def meco_raw_frames(
    root: str | Path, *, download: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) MECO ``(words, fixations)`` frames, from the same
    inputs as :func:`load_meco`."""
    from .rda import read_rda

    if download:
        download_meco(root)
    if not meco_present(root):
        raise FileNotFoundError(
            f"{root} does not hold MECO's two reports, {_MECO_FIXATIONS} and "
            f"{_MECO_WORDS}: pass download=True, or put them there."
        )
    reports = []
    for done, name in enumerate(_MECO_REPORTS):
        progress.report(done, 2, unit="reports", detail=f"Reading {name}")
        reports.extend(read_rda(Path(root) / name).values())
    progress.report(2, 2, unit="reports")
    fixation_report, word_report = reports
    fixations = _meco_fixations(fixation_report)
    words = _meco_words(fixations).merge(
        _meco_measures(word_report), on=["trial", "ianum"], how="left"
    )
    return words, fixations


#: The app's measures and popEye's names for them.
_MECO_MEASURES = dict(
    measure_tfd="dur",
    measure_ffd="firstfix.dur",
    measure_fprt="firstrun.dur",
    measure_rpd="firstrun.gopast",
    measure_nfix="nfix",
    measure_skip="firstrun.skip",
    measure_reg_in="reg.in",
    measure_reg_out="firstrun.reg.out",
)
MECO_WORD_SCHEMA = dict(
    participant="uniform_id",
    trial="trial",
    text_id="itemid",
    word_id="ianum",
    text="ia",
    line="line",
    left="left",
    right="right",
    top="top",
    bottom="bottom",
    **_MECO_MEASURES,
)
MECO_FIX_SCHEMA = dict(
    participant="uniform_id",
    trial="trial",
    text_id="itemid",
    timestamp="start",
    duration="dur",
    x="xs",
    y="ys",
    fixation_id="fixid",
    word_id="ianum",
)

#: Kept under its own name: the reader's lab.
_MECO_KEPT = ("lang",)


def load_meco(
    root: str | Path, *, download: bool = False, names: str = "source"
) -> ScanpathData:
    """Load wave 1 of MECO's second-language reading data (MECO L2), ready to plot.

    A participant is MECO's ``uniform_id`` (``"du_1"``), its lab's code and a number. The
    code, which is also in the fixations' ``lang``, stands for the participants' first
    language, which is English in ``en`` alone. All read the same 12 English texts, ``"1"``
    to ``"12"``, though a lab can have line breaks and letter sizes of its own. A trial is
    one participant's reading of one, ``<participant>-<text>`` (``"du_1-1"``).

    MECO has no table of word positions. The word boxes are worked out from its fixation
    report, which gives the screen position of every fixation, the letter MECO's analysis
    assigned it to and the middle of each line. Reading measures are MECO's own, which it
    publishes for 4,765 of the 6,501 trials. Fixations are where they were recorded.

    The monitor was 1920×1080, and 1600×1024 in the Russian lab (``ru``). Pass that as
    ``canvas_size`` to [`plot_scanpath`][scanpath_studio.api.plot_scanpath] for
    true-to-scale rendering.

    Args:
        root: The folder holding MECO's fixation and word reports, or to download them
            into.
        download: Fetch the reports on first use, 37 MB.
        names: ``"source"`` for popEye's column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names.

    Examples:
        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_meco("data/MECO", download=True)
        fig = sps.plot_scanpath(
            words, fixations, "du_1", "du_1-1", canvas_size=(1920, 1080)
        )
        ```
    """
    words_raw, fixations_raw = meco_raw_frames(root, download=download)
    return normalize_meco(words_raw, fixations_raw, names=names)


def normalize_meco(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, *, names: str
) -> ScanpathData:
    from .. import api

    return api.load_scanpath_data(
        words=words_raw,
        fixations=fixations_raw,
        word_schema=dict(MECO_WORD_SCHEMA),
        fixation_schema=dict(MECO_FIX_SCHEMA),
        keep_columns=_MECO_KEPT,
        names=names,
    )


_EXPECTED_FILES = f"""\
**Expected files**: MECO's fixation and word reports from OSF, directly in the
folder or fetched by **Download**:
```
<dir>/
├─ {_MECO_FIXATIONS}
└─ {_MECO_WORDS}
```
"""


MECO = PublicCorpus(
    key="meco",
    short="MECO",
    datasets=(
        PublicDataset(
            choice="MECO — L2 · Wave 1",
            short="MECO L2 · Wave 1",
            language="English (mostly L2)",
            size="542 participants · 12 texts",
            description="Multilingual Eye-movement Corpus: readers with 12 first "
            "languages, one of them English, all reading the same 12 English texts.",
            reading_note="Word boxes are worked out from the fixations. MECO has no "
            "table of them, but gives the screen position of every fixation and the "
            "letter it fell on, which settle where each letter was. Texts are "
            "drawn on a 1920 × 1080 px screen. The Russian lab's was 1600 × 1024 px. "
            "MECO publishes reading measures for 4,765 of the 6,501 trials.",
            published_counts={
                "Participants": 542,
                "Texts": 12,
                "Trials": 6501,
                "Words": 898129,
                "Fixations": 1211338,
            },
            published_counts_source="Counted from the OSF reports.",
            download_size=sum(pin.size for pin in _MECO_REPORTS.values()),
        ),
    ),
    link="https://meco-read.com",
    provides="Fixations with their recorded positions and per-word reading "
    "measures. Word boxes are worked out from the letter each fixation fell on.",
    citation=CorpusCitation(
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
    screen=MECO_MONITOR,
    # The app's Trial ID is the headless one: reader + text.
    schemas=(MECO_WORD_SCHEMA, MECO_FIX_SCHEMA),
    folder="data/MECO",
    folder_help="The folder to download the MECO reports into. They stay "
    "there, so only the first load downloads them.",
    expected_files=lambda: _EXPECTED_FILES,
    cli_help="Load MECO, the Multilingual Eye-movement Corpus, from DIR, "
    "downloading its two reports (37 MB) on first use: MECO L2 wave 1, readers "
    "with 12 first languages reading English texts. A participant is MECO's uniform_id, the lab's code "
    "and a number (e.g. du_1). A trial is one participant reading one of the 12 "
    "texts, named <participant>-<text> (e.g. du_1-1). The Russian lab's screen was "
    "1600x1024 (--canvas), the others' 1920x1080.",
)
