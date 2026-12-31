"""MECO, the Multilingual Eye-movement Corpus: its loader, and what the app
says about it (`MECO`).

https://meco-read.com. In MECO L1 readers read 12 texts in their first language,
a dataset per language: wave 1 (Siegelman et al. 2022) has 13. In MECO L2 they
read the same 12 English texts, in their second language everywhere but in the
English-speaking labs (``en``, ``en_uk``), a dataset per wave: 542 readers in 12
labs in wave 1 (Kuperman et al. 2023), and 663 in 16 labs in wave 2 (Kuperman et
al. 2025).

OSF holds the data as popEye reports in R data files. The fixation report has a
row per fixation, with its screen position and the word, line and letter it was
assigned to; the word report has the reading measures, for part of the L2
readings.

The release has no table of word positions, but the fixations settle them. popEye
laid each text out letter by letter from one side of the text, and assigned each
fixation to a line and to the nearest letter of it. ``line.let`` counts that
letter on its line, ``word.land`` in its word, and ``ym`` is the y of the line's
middle. All readers of a lab agree on where a word starts (`_meco_words`). The
Beijing lab of L2's wave 2 (``ch_s``) justified its texts, which popEye cannot lay
out. Its report comes from Data Viewer and names a fixation's word but not its line
or letter, so its readings have no word boxes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from ..shared import progress
from ..shared.citation import CorpusCitation
from .corpus_spec import CorpusFamily, LoaderOption, PublicCorpus, PublicDataset
from .datasets import OsfFile, fetch_to_file

if TYPE_CHECKING:
    from ..api import ScanpathData

#: popEye's letter widths in px for Arial at 20 pt, the Serbian lab's font, for
#: every character of the texts.
_ARIAL_20 = {
    letter: width
    for width, letters in {
        5: "'’",
        6: "ijl",
        7: "f",
        8: " .,:;tI“”",
        9: "r-",
        12: "x",
        13: "vzJ",
        14: "cksy",
        15: "abdeghnopquL0123456789",
        16: "T",
        17: "FPVXZ",
        18: "ABEKSY",
        19: "wHNU",
        20: "CDR",
        21: "GOQ",
        22: "m",
        23: "M",
        28: "W",
    }.items()
    for letter in letters
}


def _korean_letter(letter: str) -> int:
    """The width in px of a letter of the Korean texts: a Hangul syllable's, or
    half of it."""
    return 32 if "가" <= letter <= "힣" else 16


@dataclass(frozen=True)
class LabLayout:
    """Where popEye laid out a lab's lines, in px."""

    #: The x a line starts at.
    start: int = 100
    #: The width of every letter, or of a given one.
    letter: int | Callable[[str], int] = 15
    #: Lines run from ``start`` to the left.
    right_to_left: bool = False

    def width(self, text: str) -> int:
        """The width of ``text``."""
        if isinstance(self.letter, int):
            return len(text) * self.letter
        return sum(map(self.letter, text))


@dataclass(frozen=True)
class MecoRelease:
    """One wave of MECO L1 or L2: its two reports on OSF and its labs' layouts.

    The pins' ids are the files' storage paths."""

    fixations: str
    words: str
    pins: tuple[OsfFile, OsfFile]
    #: The layout of each lab that did not use the default one.
    layouts: Mapping[str, LabLayout] = field(default_factory=dict)
    #: MECO L1's languages, a dataset each, and the lab that read in each.
    languages: Mapping[str, str] = field(default_factory=dict)

    @property
    def reports(self) -> dict[str, OsfFile]:
        """Each report's file name and pin, the fixations' first."""
        return dict(zip((self.fixations, self.words), self.pins, strict=True))

    @property
    def size(self) -> int:
        """The bytes of both reports."""
        return sum(pin.size for pin in self.pins)


MECO_RELEASES = {
    "l1_wave1": MecoRelease(
        fixations="joint_l1_fixation_report_2.1.rda",
        words="joint_l1_data_trimmed_version2.1.rda",
        pins=(
            OsfFile("6996d73200304e86926568cf", 1, 29_635_196),
            OsfFile("6996d71d00304e86926568b7", 1, 8_591_504),
        ),
        layouts={
            "du": LabLayout(letter=16),
            "he": LabLayout(start=1820, letter=16, right_to_left=True),
            "ko": LabLayout(start=200, letter=_korean_letter),
        },
        languages={
            "dutch": "du",
            "english": "en",
            "estonian": "ee",
            "finnish": "fi",
            "german": "ge",
            "greek": "gr",
            "hebrew": "he",
            "italian": "it",
            "korean": "ko",
            "norwegian": "no",
            "russian": "ru",
            "spanish": "sp",
            "turkish": "tr",
        },
    ),
    "l2_wave1": MecoRelease(
        fixations="joint_l2_fixation_trimmed_report_2.2.rda",
        words="joint_data_l2_trimmed_version2.2.rda",
        pins=(
            OsfFile("6996dc0e7c812d2f5a7b0844", 1, 32_816_760),
            OsfFile("6996dc0aecb34f4a8b656644", 1, 6_352_908),
        ),
        layouts={"du": LabLayout(letter=16)},
    ),
    "l2_wave2": MecoRelease(
        fixations="joint_fix_trimmed_L2_wave2_version2.2.rda",
        words="joint_data_trimmed_L2_wave2_version2.2.rda",
        pins=(
            OsfFile("6996dd587ea230b367655f0a", 1, 38_399_136),
            OsfFile("6996dd567c812d2f5a7b09b9", 1, 7_358_216),
        ),
        layouts={
            "ge_zu": LabLayout(letter=11),
            "ru_mo": LabLayout(letter=16),
            "se": LabLayout(letter=_ARIAL_20.__getitem__),
        },
    ),
}
_DEFAULT_RELEASE = "l2_wave1"

#: The screen the texts are drawn on, most labs' monitor (supplement S3 of the
#: wave 1 papers, S2 of L2's wave 2 one). It holds every lab's text.
MECO_MONITOR = (1920, 1080)
#: The Russian lab's monitor in wave 1.
_RUSSIAN_MONITOR = (1600, 1024)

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


def _meco_release(release: str) -> MecoRelease:
    if release not in MECO_RELEASES:
        raise ValueError(
            f"MECO has no release {release!r}: pass one of {', '.join(MECO_RELEASES)}."
        )
    return MECO_RELEASES[release]


def _meco_lab(release: str, language: str | None) -> str | None:
    """The lab whose rows a load keeps, or ``None`` for every lab's.

    An L1 release needs its ``language``: the labs number their own texts, so
    text ``"1"`` of one language is not that of another."""
    languages = _meco_release(release).languages
    if language is None and not languages:
        return None
    if not languages:
        raise ValueError(f"MECO's {release} is all in English: leave out language.")
    if language is None or language not in languages:
        raise ValueError(
            f"MECO's {release} has a dataset per language: pass one of "
            f"{', '.join(languages)} as language, not {language!r}."
        )
    return languages[language]


def meco_present(
    root: str | Path, *, release: str = _DEFAULT_RELEASE, language: str | None = None
) -> bool:
    """True when ``root`` holds both reports of a MECO release."""
    del language  # The languages of a release share its reports.
    found = meco_files(root, release=release)
    return len(found) == len(_meco_release(release).reports)


def meco_files(
    root: str | Path, *, release: str = _DEFAULT_RELEASE, language: str | None = None
) -> list[Path]:
    """The files :func:`download_meco` writes that ``root`` holds now."""
    del language  # The languages of a release share its reports.
    paths = (Path(root) / name for name in _meco_release(release).reports)
    return [path for path in paths if path.is_file()]


def download_meco(
    root: str | Path, *, release: str = _DEFAULT_RELEASE, language: str | None = None
) -> Path:
    """Download a release's fixation and word reports from OSF into ``root``.

    Skips a report already there, so it is safe to call again. Each file is
    pinned to one OSF version and its size, and a download of any other size is
    refused.
    """
    del language  # The languages of a release share its reports.
    reports = _meco_release(release).reports
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for name, pin in reports.items():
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
    kept once. Rows are not stored in time order, which ``fixid`` gives. The
    Danish lab's 17 pilot and test recordings are in wave 2's report without a
    ``uniform_id``, so they are not among MECO's readers and are left out.
    """
    fixations = report[_MECO_FIXATION_COLUMNS].dropna(subset=["uniform_id"])
    fixations = fixations.drop_duplicates()
    fixations = fixations.sort_values(["uniform_id", "itemid", "fixid"])
    item = fixations["itemid"].astype(int).astype(str)
    return fixations.assign(
        itemid=item,
        trial=fixations["uniform_id"] + "-" + item,
        # Blank for a fixation off the text.
        ianum=fixations["ianum"].astype("Int64"),
        line=fixations["line"].astype("Int64"),
    ).reset_index(drop=True)


#: What names a text as one lab laid it out.
_LAB_TEXT = ["lang", "itemid"]


def _meco_words(
    fixations: pd.DataFrame,
    names: pd.DataFrame,
    layouts: Mapping[str, LabLayout],
) -> pd.DataFrame:
    """Every word of every reading, with its box, which is the same for all of a
    lab's readers of the text.

    A fixation on letter ``word.land`` of a word (0 is the blank before it) and
    letter ``line.let`` of its line puts the word's first letter at their
    difference. The box spans the cells of the word's letters and the height of
    one line. ``names`` has every word of each lab's texts, fixated or not.
    """
    on_letter = fixations[fixations["word.land"] >= 1]
    words = on_letter[[*_LAB_TEXT, "ianum", "ia", "line", "ym"]].assign(
        before=on_letter["line.let"] - on_letter["word.land"]
    )
    words = _with_unread_words(words.drop_duplicates(), names)
    if words.duplicated([*_LAB_TEXT, "ianum"]).any():
        raise ValueError("MECO's fixation report places a word at more than one spot.")
    line_height = words.groupby(_LAB_TEXT)["ym"].transform(
        lambda y: y.drop_duplicates().diff().median()
    )
    words = words.assign(
        **_word_edges(words, layouts),
        top=words["ym"] - line_height / 2,
        bottom=words["ym"] + line_height / 2,
    )
    readings = fixations[[*_LAB_TEXT, "uniform_id", "trial"]].drop_duplicates()
    return readings.merge(words, on=_LAB_TEXT)


def _with_unread_words(words: pd.DataFrame, names: pd.DataFrame) -> pd.DataFrame:
    """``words`` in reading order, with those of ``names`` no reader fixated.

    An unread word goes one blank after the word before it, or at the start of
    the next word's line, where it must end right before that word."""
    names = names.merge(words[_LAB_TEXT].drop_duplicates(), on=_LAB_TEXT)
    every = names.merge(words, on=[*_LAB_TEXT, "ianum", "ia"], how="left")
    every = every.sort_values([*_LAB_TEXT, "ianum"], ignore_index=True)
    unread = every["before"].isna()
    length = every["ia"].str.len()
    every["end"] = every["before"] + length
    by_text = every.groupby(_LAB_TEXT)
    previous, following = by_text.shift(1)[unread], by_text.shift(-1)[unread]
    # A word can hold the blank after it, as a no-break space.
    blank = 1 - every.loc[unread, "ia"].str[-1].str.isspace().astype(int)
    before = following["before"] - blank - length[unread]
    on_next_line = previous["line"] != following["line"]
    fits = before == (previous["end"] + 1).mask(on_next_line, 0)
    if not fits.all():
        raise ValueError("MECO's fixation report leaves a word without a position.")
    every.loc[unread, "before"] = before
    every.loc[unread, ["line", "ym"]] = following[["line", "ym"]]
    return every.drop(columns="end")


def _word_edges(
    words: pd.DataFrame, layouts: Mapping[str, LabLayout]
) -> dict[str, pd.Series]:
    """The left and right x of each word, given in reading order."""
    starts, ends = [], []
    order: list[int] = []
    for (lab, _, _), line in words.groupby([*_LAB_TEXT, "line"]):
        layout = layouts.get(str(lab), LabLayout())
        x, written = 0, 0
        for before, word in zip(line["before"], line["ia"], strict=True):
            x += layout.width(" " * int(before - written))
            starts.append(
                layout.start - x if layout.right_to_left else layout.start + x
            )
            width = layout.width(word)
            x += width
            ends.append(
                starts[-1] - width if layout.right_to_left else starts[-1] + width
            )
            written = before + len(word)
        order.extend(line.index)
    edges = pd.DataFrame({"start": starts, "end": ends}, index=order, dtype=float)
    return {"left": edges.min(axis=1), "right": edges.max(axis=1)}


def _meco_names(report: pd.DataFrame) -> pd.DataFrame:
    """Every word of each lab's texts, from the word report, which numbers a
    second blank in a row as a word too."""
    names = report[["lang", "itemid", "wordnum", "word"]].drop_duplicates()
    names = names[names["word"].str.strip() != ""]
    return pd.DataFrame(
        {
            "lang": names["lang"],
            "itemid": names["itemid"].astype(int).astype(str),
            "ianum": names["wordnum"].astype("Int64"),
            "ia": names["word"],
        }
    )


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
    root: str | Path,
    *,
    release: str = _DEFAULT_RELEASE,
    language: str | None = None,
    download: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) MECO ``(words, fixations)`` frames, from the same
    inputs as :func:`load_meco`."""
    from .rda import read_rda

    wave = _meco_release(release)
    lab = _meco_lab(release, language)
    if download:
        download_meco(root, release=release)
    if not meco_present(root, release=release):
        raise FileNotFoundError(
            f"{root} does not hold MECO's two reports, {wave.fixations} and "
            f"{wave.words}: pass download=True, or put them there."
        )
    reports = []
    for done, name in enumerate(wave.reports):
        progress.report(done, 2, unit="reports", detail=f"Reading {name}")
        reports.extend(read_rda(Path(root) / name).values())
    progress.report(2, 2, unit="reports")
    fixation_report, word_report = (
        report if lab is None else report[report["lang"] == lab] for report in reports
    )
    fixations = _meco_fixations(fixation_report)
    names = _meco_names(word_report)
    words = _meco_words(fixations, names, wave.layouts).merge(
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
    root: str | Path,
    *,
    release: str = _DEFAULT_RELEASE,
    language: str | None = None,
    download: bool = False,
    names: str = "source",
) -> ScanpathData:
    """Load a dataset of MECO, the Multilingual Eye-movement Corpus, ready to plot.

    - **MECO L1**, a dataset per language: participants reading 12 texts in their first
      language. ``release="l1_wave1"`` has 13 languages.
    - **MECO L2**, a dataset per wave: ``"l2_wave1"`` (the default) and ``"l2_wave2"``.
      All participants read the same 12 English texts. English is the first language of
      those of ``en`` (wave 1) and ``en_uk`` (wave 2) and a second language for the others.

    A participant is MECO's ``uniform_id`` (``"du_13"``), its lab's code and a number. Many
    of MECO L1 read for MECO L2 too, under the same name. The code is also in the
    fixations' ``lang``. A trial is one participant's reading of one text,
    ``<participant>-<text>`` (``"du_13-1"``). A lab can have line breaks and letter sizes
    of its own.

    MECO has no table of word positions. The word boxes are worked out from its fixation
    report, which gives the screen position of every fixation, the letter MECO's analysis
    assigned it to and the middle of each line. The report has neither letters nor lines
    for the Beijing lab of L2's wave 2 (``ch_s``), so its 355 trials have fixations but no
    words or measures. Reading measures are MECO's own. It publishes them for all of
    MECO L1, for 4,765 of the 6,501 trials of L2's wave 1 and for 5,262 of the other 7,400
    of its wave 2. Fixations are where they were recorded.

    Texts fit a 1920×1080 screen, the monitor of most labs. Pass that as ``canvas_size``
    to [`plot_scanpath`][scanpath_studio.api.plot_scanpath] for true-to-scale rendering.
    The Russian lab of both first waves (``ru``) had one of 1600×1024.

    Args:
        root: The folder holding MECO's fixation and word reports, or to download them
            into. All releases can share it.
        release: ``"l1_wave1"``, ``"l2_wave1"`` or ``"l2_wave2"``.
        language: The language of a MECO L1 dataset, such as ``"dutch"``; required there.
            An unknown one's error lists them all.
        download: Fetch the release's two reports on first use, 36 to 44 MB.
        names: ``"source"`` for popEye's column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names.

    Examples:
        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_meco(
            "data/MECO", release="l1_wave1", language="dutch", download=True
        )
        fig = sps.plot_scanpath(
            words, fixations, "du_13", "du_13-1", canvas_size=(1920, 1080)
        )
        ```
    """
    words_raw, fixations_raw = meco_raw_frames(
        root, release=release, language=language, download=download
    )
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


def _expected_files(release: str, language: str | None = None) -> str:
    del language  # The languages of a release share its reports.
    wave = _meco_release(release)
    return f"""\
**Expected files**: MECO's fixation and word reports from OSF, directly in the
folder or fetched by **Download**:
```
<dir>/
├─ {wave.fixations}
└─ {wave.words}
```
"""


_L1_WAVE_1_PAPER = CorpusCitation(
    key="siegelman2022meco",
    name="MECO L1 wave 1",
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
)
_L2_WAVE_1_PAPER = CorpusCitation(
    key="kuperman2023meco",
    name="MECO L2 wave 1",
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
)
_L2_WAVE_2_PAPER = CorpusCitation(
    key="kuperman2025meco",
    name="MECO L2 wave 2",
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
)

_BOXES_NOTE = (
    "Word boxes are worked out from the fixations. MECO has no table of them, but "
    "gives the screen position of every fixation and the letter it fell on, which "
    "settle where each letter was. "
)

#: MECO L1 wave 1's participants, trials, words and fixations, by language.
_L1_WAVE_1_COUNTS = {
    "dutch": (45, 363, 67595, 86241),
    "english": (46, 482, 84610, 97736),
    "estonian": (52, 462, 60064, 109063),
    "finnish": (49, 534, 66064, 105984),
    "german": (45, 447, 75631, 111555),
    "greek": (45, 355, 61524, 81401),
    "hebrew": (47, 406, 66381, 95429),
    "italian": (54, 491, 86915, 122451),
    "korean": (32, 238, 35585, 43713),
    "norwegian": (42, 359, 63291, 85241),
    "russian": (46, 447, 68331, 82222),
    "spanish": (48, 432, 87275, 118166),
    "turkish": (29, 224, 31930, 58333),
}


def _l1_wave_1_dataset(language: str) -> PublicDataset:
    """One language of MECO L1's wave 1."""
    name = language.title()
    participants, trials, words, fixations = _L1_WAVE_1_COUNTS[language]
    russian = language == "russian"
    return PublicDataset(
        choice=f"MECO — L1 · {name} · Wave 1",
        short=f"MECO L1 · {name} · Wave 1",
        variant=f"l1_wave1_{language}",
        variant_label=f"L1 · {name} · Wave 1",
        options={"release": "l1_wave1", "language": language},
        language=f"{name} (L1)",
        size=f"{participants} participants · 12 texts",
        description=f"Multilingual Eye-movement Corpus: native readers of {name}, "
        "reading 12 encyclopedic texts in their language.",
        reading_note=_BOXES_NOTE.rstrip(),
        published_counts={
            "Participants": participants,
            "Texts": 12,
            "Trials": trials,
            "Words": words,
            "Fixations": fixations,
        },
        published_counts_source="Counted from the OSF reports.",
        download_size=MECO_RELEASES["l1_wave1"].size,
        download_name="MECO L1 · Wave 1",
        screen=_RUSSIAN_MONITOR if russian else None,
        citation=_L1_WAVE_1_PAPER,
        citation_name="meco_l1_wave1",
    )


MECO = PublicCorpus(
    key="meco",
    short="MECO",
    datasets=(
        *map(_l1_wave_1_dataset, MECO_RELEASES["l1_wave1"].languages),
        PublicDataset(
            choice="MECO — L2 · Wave 1",
            short="MECO L2 · Wave 1",
            variant="l2_wave1",
            variant_label="L2 · Wave 1",
            options={"release": "l2_wave1"},
            language="English (mostly L2)",
            size="542 participants · 12 texts",
            description="Multilingual Eye-movement Corpus: readers with 12 first "
            "languages, one of them English, all reading the same 12 English texts.",
            reading_note=_BOXES_NOTE + "Texts are "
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
            download_size=MECO_RELEASES["l2_wave1"].size,
        ),
        PublicDataset(
            choice="MECO — L2 · Wave 2",
            short="MECO L2 · Wave 2",
            variant="l2_wave2",
            variant_label="L2 · Wave 2",
            options={"release": "l2_wave2"},
            language="English (mostly L2)",
            size="663 participants · 12 texts",
            description="Multilingual Eye-movement Corpus: readers with 13 first "
            "languages, one of them English, all reading the same 12 English texts as "
            "in wave 1.",
            reading_note=_BOXES_NOTE + "It gives no letters or lines for "
            "the 355 trials of the Beijing lab (ch_s), which show fixations without "
            "the text. Texts are "
            "drawn on a 1920 × 1080 px screen, the monitor of most labs. "
            "MECO publishes reading measures for 5,262 of the other 7,400 trials.",
            published_counts={
                "Participants": 663,
                "Texts": 12,
                "Trials": 7755,
                "Words": 1022513,
                "Fixations": 1415138,
            },
            published_counts_source="Counted from the OSF reports.",
            download_size=MECO_RELEASES["l2_wave2"].size,
            citation=_L2_WAVE_2_PAPER,
        ),
    ),
    family=CorpusFamily(
        name="MECO — Multilingual Eye-movement Corpus",
        variant_kind="language and wave",
        language="13 languages",
        download_size=sum(wave.size for wave in MECO_RELEASES.values()),
        published_counts={"Participants": 1339, "Texts": 168},
        published_counts_source=(
            "Counted from the OSF reports. 446 participants read for both MECO L1 "
            "and L2. Each L1 language has 12 texts, and the two L2 waves share 12."
        ),
    ),
    link="https://meco-read.com",
    provides="Fixations with their recorded positions and per-word reading "
    "measures. Word boxes are worked out from the letter each fixation fell on.",
    citation=_L2_WAVE_1_PAPER,
    screen=MECO_MONITOR,
    # The app's Trial ID is the headless one: reader + text.
    schemas=(MECO_WORD_SCHEMA, MECO_FIX_SCHEMA),
    folder="data/MECO",
    folder_help="The folder to download the MECO reports into. They stay "
    "there, so only the first load downloads them.",
    expected_files=_expected_files,
    cli_help="Load a dataset of MECO, the Multilingual Eye-movement Corpus, from "
    "DIR, downloading its two reports (36 to 44 MB) on first use. --meco-release "
    "and --meco-language name it. A participant is MECO's uniform_id, the lab's code "
    "and a number (e.g. du_13). A trial is one participant reading one of the 12 "
    "texts, named <participant>-<text> (e.g. du_13-1). Texts fit a 1920x1080 "
    "screen; the Russian lab's of wave 1 was 1600x1024 (--canvas in MECO L2).",
    options=(
        LoaderOption(
            keyword="release",
            flag="release",
            choices=tuple(MECO_RELEASES),
            default=_DEFAULT_RELEASE,
            help="MECO release for --meco: wave 1 of MECO L1, reading in the first "
            "language, or wave 1 (the default) or 2 of MECO L2, reading in English.",
        ),
        LoaderOption(
            keyword="language",
            flag="language",
            choices=tuple(MECO_RELEASES["l1_wave1"].languages),
            help="The language of a MECO L1 dataset, required with --meco-release "
            "l1_wave1.",
        ),
    ),
)
