"""MECO, the Multilingual Eye-movement Corpus: its loader, and what the app
says about it (`MECO`).

https://meco-read.com: MECO L2, whose two waves are a dataset each. In wave 1
(Kuperman et al. 2023) 542 readers in 12 labs, and in wave 2 (Kuperman et al.
2025) 663 readers in 16 labs, read the same 12 English texts, in their second
language everywhere but in the English-speaking labs (``en``, ``en_uk``). OSF
holds the data as popEye reports in R data files. The fixation report has a row
per fixation, with its screen position and the word and line popEye assigned it to.

MECO publishes no positions of its words or letters, and the app works out none:
a figure shows the fixations where they were recorded, without the text. The app's
words table needs word boxes, so MECO's per-word reading measures are not loaded.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

from ..shared import progress
from ..shared.citation import CorpusCitation
from .corpus_spec import CorpusFamily, LoaderOption, PublicCorpus, PublicDataset
from .datasets import OsfFile, fetch_to_file

if TYPE_CHECKING:
    from ..api import ScanpathData


@dataclass(frozen=True)
class MecoRelease:
    """One wave of MECO L2: its fixation report on OSF.

    The pin's id is the file's storage path."""

    fixations: str
    pin: OsfFile


MECO_RELEASES = {
    "l2_wave1": MecoRelease(
        fixations="joint_l2_fixation_trimmed_report_2.2.rda",
        pin=OsfFile("6996dc0e7c812d2f5a7b0844", 1, 32_816_760),
    ),
    "l2_wave2": MecoRelease(
        fixations="joint_fix_trimmed_L2_wave2_version2.2.rda",
        pin=OsfFile("6996dd587ea230b367655f0a", 1, 38_399_136),
    ),
}
_DEFAULT_RELEASE = "l2_wave1"

#: The screen a figure is drawn on, most labs' monitor (supplement S3 of the
#: wave 1 paper, S2 of the wave 2 one).
MECO_MONITOR = (1920, 1080)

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
    "line",
    "ianum",
    "ia",
]


def _meco_release(release: str) -> MecoRelease:
    if release not in MECO_RELEASES:
        raise ValueError(
            f"MECO has no release {release!r}: pass one of {', '.join(MECO_RELEASES)}."
        )
    return MECO_RELEASES[release]


def meco_present(root: str | Path, *, release: str = _DEFAULT_RELEASE) -> bool:
    """True when ``root`` holds a MECO release's fixation report."""
    return bool(meco_files(root, release=release))


def meco_files(root: str | Path, *, release: str = _DEFAULT_RELEASE) -> list[Path]:
    """The files :func:`download_meco` writes that ``root`` holds now."""
    path = Path(root) / _meco_release(release).fixations
    return [path] if path.is_file() else []


def download_meco(root: str | Path, *, release: str = _DEFAULT_RELEASE) -> Path:
    """Download a release's fixation report from OSF into ``root``.

    Skips a report already there, so it is safe to call again. The file is
    pinned to one OSF version and its size, and a download of any other size is
    refused.
    """
    wave = _meco_release(release)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if not (root / wave.fixations).is_file():
        print(f"Downloading MECO's {wave.fixations} from {wave.pin.url} …")
        fetch_to_file(
            wave.pin.url,
            root / wave.fixations,
            detail=f"MECO {wave.fixations}",
            size=wave.pin.size,
        )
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
    # The app's own ``line`` is one it works out from word boxes.
    fixations = fixations.rename(columns={"line": "assigned_line"})
    fixations = fixations.drop_duplicates()
    fixations = fixations.sort_values(["uniform_id", "itemid", "fixid"])
    item = fixations["itemid"].astype(int).astype(str)
    return fixations.assign(
        itemid=item,
        trial=fixations["uniform_id"] + "-" + item,
        # Blank for a fixation off the text.
        ianum=fixations["ianum"].astype("Int64"),
        assigned_line=fixations["assigned_line"].astype("Int64"),
    ).reset_index(drop=True)


def meco_raw_frames(
    root: str | Path, *, release: str = _DEFAULT_RELEASE, download: bool = False
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) MECO ``(words, fixations)`` frames, from the same
    inputs as :func:`load_meco`. ``words`` is empty."""
    from .rda import read_rda

    wave = _meco_release(release)
    if download:
        download_meco(root, release=release)
    if not meco_present(root, release=release):
        raise FileNotFoundError(
            f"{root} does not hold MECO's fixation report, {wave.fixations}: pass "
            "download=True, or put it there."
        )
    progress.report(0, 1, unit="reports", detail=f"Reading {wave.fixations}")
    (report,) = read_rda(Path(root) / wave.fixations).values()
    progress.report(1, 1, unit="reports")
    return pd.DataFrame(), _meco_fixations(report)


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


def load_meco(
    root: str | Path,
    *,
    release: str = _DEFAULT_RELEASE,
    download: bool = False,
    names: str = "source",
) -> ScanpathData:
    """Load a wave of MECO's second-language reading data (MECO L2), ready to plot.

    A participant is MECO's ``uniform_id`` (``"du_10"``), its lab's code and a number. The
    code is also in the fixations' ``lang``. The participants of ``en`` (wave 1) and
    ``en_uk`` (wave 2) are native readers of English, all others read it as a second
    language. All read the same 12 English texts, ``"1"`` to ``"12"``. A trial is one
    participant's reading of one, ``<participant>-<text>`` (``"du_10-1"``).

    Fixations are where they were recorded. MECO publishes no positions of its words, so
    the words table is empty and a figure shows the fixations without the text. The word
    and line MECO's analysis assigned each fixation to are kept as ``ia`` and
    ``assigned_line``.
    The report has no lines for the Beijing lab of wave 2 (``ch_s``).

    The screen was 1920×1080 in most labs. Pass that as ``canvas_size`` to
    [`plot_scanpath`][scanpath_studio.api.plot_scanpath] for true-to-scale rendering. The
    papers list 1600×1024 for ``ru`` in wave 1 and, in wave 2, 1600×1024 for ``ba``,
    1280×1024 for ``ge_zu`` and ``se``, and 1024×768 for ``ch_s``. Part of the recorded
    fixations of ``ba``, ``se`` and ``ch_s`` lie outside those.

    Args:
        root: The folder holding MECO's fixation report, or to download it into. Both
            waves can share it.
        release: ``"l2_wave1"`` or ``"l2_wave2"``.
        download: Fetch the wave's report on first use, 31 or 37 MB.
        names: ``"source"`` for popEye's column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names. ``words`` has no rows.

    Examples:
        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_meco("data/MECO", download=True)
        fig = sps.plot_scanpath(
            words, fixations, "du_10", "du_10-1", canvas_size=(1920, 1080)
        )
        ```
    """
    words_raw, fixations_raw = meco_raw_frames(root, release=release, download=download)
    return normalize_meco(words_raw, fixations_raw, names=names)


def normalize_meco(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, *, names: str
) -> ScanpathData:
    from .. import api

    return api.load_scanpath_data(
        words=None if words_raw.empty else words_raw,
        fixations=fixations_raw,
        fixation_schema=dict(MECO_FIX_SCHEMA),
        keep_columns=MECO.keep_columns,
        names=names,
    )


def _expected_files(release: str) -> str:
    wave = _meco_release(release)
    return f"""\
**Expected file**: MECO's fixation report from OSF, directly in the folder or
fetched by **Download**:
```
<dir>/
└─ {wave.fixations}
```
"""


_WAVE_1_PAPER = CorpusCitation(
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
_WAVE_2_PAPER = CorpusCitation(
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

_NO_TEXT_NOTE = (
    "Fixations are drawn where they were recorded. MECO publishes no positions of its "
    "words, so the text and word boxes are not shown. "
)

MECO = PublicCorpus(
    key="meco",
    short="MECO",
    datasets=(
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
            reading_note=_NO_TEXT_NOTE + "The frame is 1920 × 1080 px, the screen of "
            "every lab but the Russian one (ru), whose was 1600 × 1024 px.",
            published_counts={
                "Participants": 542,
                "Texts": 12,
                "Trials": 6501,
                "Fixations": 1211338,
            },
            published_counts_source="Counted from the OSF report.",
            download_size=MECO_RELEASES["l2_wave1"].pin.size,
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
            reading_note=_NO_TEXT_NOTE + "The frame is 1920 × 1080 px, the screen of "
            "most labs. MECO's paper lists smaller ones for ba, ch_s, ge_zu and se.",
            published_counts={
                "Participants": 663,
                "Texts": 12,
                "Trials": 7755,
                "Fixations": 1415138,
            },
            published_counts_source="Counted from the OSF report.",
            download_size=MECO_RELEASES["l2_wave2"].pin.size,
            citation=_WAVE_2_PAPER,
        ),
    ),
    family=CorpusFamily(
        name="MECO — Multilingual Eye-movement Corpus",
        variant_kind="wave",
        language="English (mostly L2)",
        download_size=sum(wave.pin.size for wave in MECO_RELEASES.values()),
        published_counts={"Participants": 1205, "Texts": 12},
        published_counts_source=(
            "Counted from the OSF reports. The waves share their 12 texts and no "
            "participants."
        ),
    ),
    link="https://meco-read.com",
    provides="Fixations with their recorded positions, and the word and line each "
    "was assigned to. MECO publishes no word positions, so the text is not shown.",
    citation=_WAVE_1_PAPER,
    screen=MECO_MONITOR,
    screen_assumed=True,  # Labs in both waves used smaller monitors too.
    # The reader's lab and the word and line popEye assigned each fixation to.
    keep_columns=("lang", "ia", "assigned_line"),
    # The app's Trial ID is the headless one: reader + text.
    schemas=({}, MECO_FIX_SCHEMA),
    folder="data/MECO",
    folder_help="The folder to download MECO's fixation reports into. They stay "
    "there, so only the first load downloads them.",
    expected_files=_expected_files,
    cli_help="Load MECO, the Multilingual Eye-movement Corpus, from DIR, "
    "downloading its fixation report (31 or 37 MB) on first use: MECO L2, readers "
    "with many first languages reading English texts, in the wave --meco-release "
    "names. A participant is MECO's uniform_id, the lab's code "
    "and a number (e.g. du_10). A trial is one participant reading one of the 12 "
    "texts, named <participant>-<text> (e.g. du_10-1). MECO publishes "
    "no word positions, so figures show the fixations without the text.",
    options=(
        LoaderOption(
            keyword="release",
            flag="release",
            choices=tuple(MECO_RELEASES),
            default=_DEFAULT_RELEASE,
            help="MECO release for --meco: MECO L2's wave 1 (the default) or wave 2.",
        ),
    ),
)
