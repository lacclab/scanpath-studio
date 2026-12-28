"""MECO, the Multilingual Eye-movement Corpus: its loader, and what the app
says about it (`MECO`).

Siegelman et al. 2022, 2025 and Kuperman et al. 2023, 2025,
https://meco-read.com. Labs around the world recorded readers of their own
language reading twelve encyclopedic texts (L1), and readers of English as a
second language reading twelve English texts (L2), in two waves. Each wave is
published on OSF as popEye reports in R data files. The app reads the fixation
report: one row per fixation, with its screen position and the letter, word and
line popEye assigned it to.

The release ships no word positions, so MECO has no Words table and its texts
are not drawn: nothing here is reconstructed. The *reconstructed images* the
release has of L1 wave 2's texts are not the screens shown either, since their
scale and margins differ from the recorded positions.
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from ..shared import atomic_write, progress
from ..shared.citation import CorpusCitation
from .corpus_spec import (
    CorpusFamily,
    LoaderOption,
    NamedReadings,
    PublicCorpus,
    PublicDataset,
)
from .datasets import OsfFile, fetch_to_file

if TYPE_CHECKING:
    from ..api import ScanpathData

#: The screen a MECO dataset is drawn on where no one published screen is its
#: readers' own: most labs' monitor, which every lab's recorded text fits.
MECO_CANVAS = (1920, 1080)

#: The labs whose published monitor is not `MECO_CANVAS`, per release: from
#: supplement S3 of each wave 1 paper, Table 10 of the L1 wave 2 paper and
#: supplement S2 of the L2 wave 2 paper. ``None`` marks one that cannot be the
#: recording's, as 7-27% of the lab's fixations lie to the right of it.
_OTHER_MONITORS: dict[str, dict[str, tuple[int, int] | None]] = {
    "l1_wave1": {"ru": (1600, 1024)},
    "l1_wave2": {
        "ba": None,  # 1600 × 1024
        "ch_s": (1024, 768),
        "ge_zu": (1280, 1024),
        "se": (1280, 1024),
    },
    "l2_wave1": {"ru": (1600, 1024)},
    "l2_wave2": {
        "ba": None,  # 1600 × 1024
        "ch_s": None,  # 1024 × 768
        "ge_zu": (1280, 1024),
        "se": None,  # 1280 × 1024
    },
}


@dataclass(frozen=True)
class MecoRelease:
    """One MECO release: a reader group and wave, and its pinned OSF report."""

    label: str
    fixations: OsfFile
    fixations_file: str


#: L1 is release 2.1 of OSF project 3527a, L2 release 2.2 of q9h43, the latest
#: of each. One file version each (OSF ids are the files' storage paths).
MECO_RELEASES: dict[str, MecoRelease] = {
    "l1_wave1": MecoRelease(
        "L1 · Wave 1",
        OsfFile("6996d73200304e86926568cf", 1, 29_635_196),
        "joint_l1_fixation_report_2.1.rda",
    ),
    "l1_wave2": MecoRelease(
        "L1 · Wave 2",
        OsfFile("6996d9162f3ce6907e505d0d", 1, 52_051_800),
        "joint_fix_trimmed_l1_wave2_version2.1.rda",
    ),
    "l2_wave1": MecoRelease(
        "L2 · Wave 1",
        OsfFile("6996dc0e7c812d2f5a7b0844", 1, 32_816_760),
        "joint_l2_fixation_trimmed_report_2.2.rda",
    ),
    "l2_wave2": MecoRelease(
        "L2 · Wave 2",
        OsfFile("6996dd587ea230b367655f0a", 1, 38_399_136),
        "joint_fix_trimmed_L2_wave2_version2.2.rda",
    ),
}

#: The table a load builds from the R file, kept beside it so that only the
#: first load reads R data. Its file name stamps the build (this number, changed
#: with anything that changes the table, and the package release) and the
#: report's size and modification time, so a newer app or a replaced report
#: builds it again.
_MECO_TABLE_VERSION = 5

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


def _meco_table_path(root: Path, release: str) -> Path:
    import hashlib

    from .. import __release__

    info = (root / _meco_release(release).fixations_file).stat()
    stamp = (_MECO_TABLE_VERSION, __release__, info.st_size, info.st_mtime_ns)
    key = hashlib.sha1(
        "|".join(map(str, stamp)).encode(), usedforsecurity=False
    ).hexdigest()
    return root / f"meco_{release}_fixations.{key[:12]}.parquet"


def _meco_built_tables(root: Path, release: str) -> list[Path]:
    """``release``'s tables in ``root``, of any build."""
    return sorted(root.glob(f"meco_{release}_*.parquet"))


def meco_present(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,  # noqa: ARG001 — one of a dataset's options
) -> bool:
    """True when ``root`` holds ``release``'s OSF fixation report, which is
    published whole: the same one whatever ``labs`` are wanted."""
    return (Path(root) / _meco_release(release).fixations_file).is_file()


def meco_files(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,  # noqa: ARG001 — one of a dataset's options
) -> list[Path]:
    """``release``'s files that ``root`` holds now: the report
    :func:`download_meco` writes and the tables a load builds from it, of any
    build. Nothing else in the folder is MECO's to remove. Every lab's readers
    are in the same file, so ``labs`` changes nothing."""
    root = Path(root)
    report = root / _meco_release(release).fixations_file
    found = [report] if report.is_file() else []
    return found + _meco_built_tables(root, release)


def meco_download_bytes(releases: Iterable[str]) -> int:
    """What :func:`download_meco` fetches for ``releases``, in bytes."""
    return sum(_meco_release(release).fixations.size for release in releases)


def download_meco(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,  # noqa: ARG001 — one of a dataset's options
) -> Path:
    """Download ``release``'s fixation report from OSF into ``root``.

    Skips a report already there, so it is safe to call again. The file is
    pinned to one OSF version and its size, and a download of any other size is
    refused. The report holds every lab, so ``labs`` changes nothing.
    """
    spec = _meco_release(release)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    dest = root / spec.fixations_file
    if not dest.is_file():
        detail = f"MECO {spec.label} fixation report"
        print(f"Downloading {detail} from {spec.fixations.url} …")
        fetch_to_file(spec.fixations.url, dest, detail=detail, size=spec.fixations.size)
    return root


def _read_meco_rda(path: Path) -> pd.DataFrame:
    """The one data frame a MECO report saves."""
    from .rda import read_rda

    frames = [v for v in read_rda(path).values() if isinstance(v, pd.DataFrame)]
    if len(frames) != 1:
        raise ValueError(f"{path.name} does not hold one MECO table.")
    return frames[0]


def _meco_item(report: pd.DataFrame) -> pd.Series:
    """``report``'s text numbers, from 1 in every lab: wave 2's labs number
    their texts from 0, wave 1's from 1."""
    item = pd.to_numeric(report["itemid"], errors="coerce")
    first = item.groupby(report["lang"].astype(str)).transform("min")
    return (item - first + 1).astype("Int64")


def _meco_fixations(report: pd.DataFrame) -> pd.DataFrame:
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
    fixations["item"] = _meco_item(fixations)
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


def _meco_build_table(root: Path, release: str) -> pd.DataFrame:
    """Read ``release``'s R report and build its Fixations table, saving it
    beside the report for the next load."""
    progress.report(0, 2, unit="steps", detail="Reading the MECO fixation report")
    report = _read_meco_rda(root / _meco_release(release).fixations_file)
    progress.report(1, 2, unit="steps", detail="Building MECO's fixations table")
    fixations = _meco_fixations(report)
    path = _meco_table_path(root, release)
    for stale in set(_meco_built_tables(root, release)) - {path}:
        with contextlib.suppress(OSError):
            stale.unlink(missing_ok=True)
    with contextlib.suppress(OSError):  # A read-only folder still loads.
        atomic_write.replace_file(path, fixations.to_parquet)
    progress.report(2, 2, unit="steps")
    return fixations


def meco_raw_frames(
    root: str | Path,
    *,
    release: str = "l1_wave1",
    labs: Iterable[str] | None = None,
    download: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) MECO ``(words, fixations)`` frames.

    The same inputs as :func:`load_meco`, before schema normalization. The
    Fixations table is popEye's fixation report, cleaned; the Words table is
    empty, as MECO publishes no word positions.
    """
    root = Path(root)
    labs = None if labs is None else list(labs)
    if labs == []:
        raise ValueError("labs names no MECO lab; leave it out to load every lab.")
    if download:
        download_meco(root, release=release)
    if not meco_present(root, release=release):
        raise FileNotFoundError(
            f"MECO {_meco_release(release).label} is not in {root}: pass "
            "download=True, or put its OSF fixation report there."
        )
    path = _meco_table_path(root, release)
    if not path.is_file():
        return pd.DataFrame(), _meco_labs(_meco_build_table(root, release), labs)
    progress.report(0, 1, unit="tables", detail="Reading the MECO fixations")
    filters = None
    if labs is not None:
        wanted = sorted({str(lab) for lab in labs})
        known = set(pd.read_parquet(path, columns=["lang"])["lang"].unique())
        if unknown := sorted(set(wanted) - known):
            raise ValueError(f"Unknown MECO labs: {unknown}")
        filters = [("lang", "in", wanted)]
    fixations = pd.read_parquet(path, filters=filters)
    progress.report(1, 1, unit="tables")
    return pd.DataFrame(), fixations.reset_index(drop=True)


def _meco_labs(frame: pd.DataFrame, labs: Iterable[str] | None) -> pd.DataFrame:
    """``frame``'s rows from ``labs`` (every row when ``None``)."""
    if labs is None:
        return frame
    wanted = {str(lab) for lab in labs}
    if unknown := sorted(wanted - set(frame["lang"].unique())):
        raise ValueError(f"Unknown MECO labs: {unknown}")
    return frame[frame["lang"].isin(wanted)].reset_index(drop=True)


# A reading is one reader's reading of one text, so the Trial ID is the reader
# and the text.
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
#: popEye's own columns a load keeps under their names: the word each fixation
#: is on, its line, and its position after popEye's drift correction.
_MECO_KEPT = ("ia", "line", "xn", "yn")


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

    MECO publishes no word positions, so the words table is empty and a figure
    shows the fixations without the text. Fixations are drawn where they were
    recorded (``xs``, ``ys``). popEye's own word (``ia``), line (``line``) and
    drift-corrected position (``xn``, ``yn``) of each are kept.

    The app lists each language of an L1 release as a dataset of its own, which
    is that language's ``labs`` here. Figures are drawn on the monitor the
    paper gives for the labs loaded. Where they had different ones, or the
    published one is narrower than the recorded text (Basque), the screen is
    1920 × 1080 px.

    Args:
        root: The folder holding the release's OSF fixation report, or to
            download it into.
        release: ``"l1_wave1"``, ``"l1_wave2"``, ``"l2_wave1"`` or
            ``"l2_wave2"``.
        labs: Load only these labs (``["en", "he"]``), by the code in each
            participant's id.
        download: Fetch the report on first use, 30–52 MB.
        names: ``"source"`` for popEye's column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names. ``words`` has no rows.

    Examples:
        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_meco("data/MECO", labs=["he"], download=True)
        fig = sps.plot_scanpath(words, fixations, "he_1", "he_1-1")
        ```
    """
    from ..api import RECORDED_SCREEN_ATTR

    labs = None if labs is None else list(labs)
    words_raw, fixations_raw = meco_raw_frames(
        root, release=release, labs=labs, download=download
    )
    data = normalize_meco(words_raw, fixations_raw, names=names)
    screen = _meco_screen(release=release, labs=labs)
    for frame in data:
        frame.attrs[RECORDED_SCREEN_ATTR] = screen
    return data


def normalize_meco(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, *, names: str
) -> ScanpathData:
    from .. import api

    return api.load_scanpath_data(
        words=None if words_raw.empty else words_raw,
        fixations=fixations_raw,
        fixation_schema=dict(MECO_FIX_SCHEMA),
        keep_columns=_MECO_KEPT,
        names=names,
    )


def _expected_files(
    release: str,
    labs: Iterable[str] | None = None,  # noqa: ARG001 — one of a dataset's options
) -> str:
    spec = MECO_RELEASES[release]
    return f"""\
**Expected file**: the OSF fixation report of {spec.label}, directly in the
folder or fetched by **Download**. It holds every language of that wave, and all
the MECO datasets can share the folder. The first load builds the wave's
fixations table from it and saves it beside the report, as
`meco_{release}_fixations.*.parquet`:
```
<dir>/
└─ {spec.fixations_file}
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

#: Each dataset's readers, texts, trials and fixations, counted from the
#: reports at the pinned OSF version through this app's own load.
_COUNTS: dict[str, tuple[int, int, int, int]] = {
    "l1_wave1_dutch": (45, 12, 363, 86241),
    "l1_wave1_english": (46, 12, 482, 97736),
    "l1_wave1_estonian": (52, 12, 462, 109063),
    "l1_wave1_finnish": (49, 12, 534, 105984),
    "l1_wave1_german": (45, 12, 447, 111555),
    "l1_wave1_greek": (45, 12, 355, 81401),
    "l1_wave1_hebrew": (47, 12, 406, 95429),
    "l1_wave1_italian": (54, 12, 491, 122451),
    "l1_wave1_korean": (32, 12, 238, 43713),
    "l1_wave1_norwegian": (42, 12, 359, 85241),
    "l1_wave1_russian": (46, 12, 447, 82222),
    "l1_wave1_spanish": (48, 12, 432, 118166),
    "l1_wave1_turkish": (29, 12, 224, 58333),
    "l1_wave2_basque": (39, 12, 466, 140498),
    "l1_wave2_brazilian_portuguese": (56, 12, 672, 159413),
    "l1_wave2_chinese_simplified": (39, 12, 325, 48580),
    "l1_wave2_chinese_traditional": (38, 12, 297, 56254),
    "l1_wave2_danish": (28, 12, 336, 93356),
    "l1_wave2_english": (50, 12, 598, 124991),
    "l1_wave2_german": (85, 24, 1020, 255822),
    "l1_wave2_hindi": (111, 24, 1332, 453803),
    "l1_wave2_icelandic": (45, 12, 539, 131700),
    "l1_wave2_norwegian": (19, 12, 227, 63313),
    "l1_wave2_russian": (40, 12, 480, 79856),
    "l1_wave2_serbian": (43, 12, 516, 101052),
    "l1_wave2_spanish": (45, 12, 540, 138024),
    "l1_wave2_turkish": (16, 12, 192, 39157),
    "l2_wave1": (542, 144, 6501, 1211338),
    "l2_wave2": (663, 192, 7755, 1415138),
}

_NO_WORDS_NOTE = (
    "MECO publishes no word positions, so the text and word boxes are not "
    "drawn. Fixations are drawn where they were recorded, and each keeps the "
    "word and line popEye assigned it to."
)
#: What a dataset adds where no one published screen is its readers' own.
_SCREEN_NOTES = {
    "l1_wave2_basque": " They are drawn on a 1920 × 1080 px screen: the 1600 × "
    "1024 px its paper gives is narrower than the recorded text.",
    "l1_wave2_german": " They are drawn on Potsdam's 1920 × 1080 px screen; "
    "Zurich's (ge_zu) was 1280 × 1024 px.",
    "l2_wave1": " They are drawn on the 1920 × 1080 px screen of every lab but "
    "the Russian one, whose was 1600 × 1024 px.",
    "l2_wave2": " They are drawn on a 1920 × 1080 px screen, which most labs "
    "had. The paper gives smaller ones for ba, ch_s, ge_zu and se, but the "
    "recorded text of all but ge_zu is wider than that.",
}


def _published_screen(release: str, labs: Iterable[str]) -> tuple[int, int] | None:
    """The monitor the paper gives for ``labs``, or ``None`` when they had
    different ones or it cannot be the recording's."""
    _meco_release(release)
    others = _OTHER_MONITORS[release]
    screens = {others.get(lab, MECO_CANVAS) for lab in labs}
    return screens.pop() if len(screens) == 1 else None


def _meco_screen(
    release: str = "l1_wave1", labs: Iterable[str] | None = None
) -> tuple[int, int]:
    """The screen a load of ``labs`` (every lab when ``None``) is drawn on."""
    return _published_screen(release, labs or ()) or MECO_CANVAS


def _wave(release: str) -> str:
    """``Wave 1``, the part of a release's label its datasets' names end in."""
    return MECO_RELEASES[release].label.rpartition(" · ")[2]


def _dataset(
    release: str, name: str, variant: str, options: Mapping[str, Any]
) -> PublicDataset:
    """The dataset called ``name`` in its corpus (``Dutch · Wave 1``), with what
    every dataset of ``release`` shares."""
    spec = MECO_RELEASES[release]
    fields = ("Participants", "Texts", "Trials", "Fixations")
    return PublicDataset(
        choice=f"MECO — {name}",
        short=f"MECO · {name}",
        description="",
        options={"release": release, **options},
        variant=variant,
        variant_label=name,
        reading_note=_NO_WORDS_NOTE,
        published_counts=dict(zip(fields, _COUNTS[variant], strict=True)),
        published_counts_source=(
            "Counted from the OSF report at the version this release pins, "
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
        reading_note=_NO_WORDS_NOTE + _SCREEN_NOTES.get(f"{release}_{key}", ""),
        screen=_published_screen(release, labs),
        size=f"Native readers from {where}, from the OSF release",
        description=f"MECO, native {language} readers in {where}, each reading up "
        "to 12 encyclopedic texts: five are the same in every language, seven were "
        "written locally on the same topics.",
    )


def _l2_dataset(release: str, labs: int) -> PublicDataset:
    """An L2 release, whole: every lab reads the same English texts."""
    dataset = _dataset(release, f"L2 English · {_wave(release)}", release, {})
    return replace(
        dataset,
        language="English (L2)",
        size=f"Second-language readers from {labs} labs, from the OSF release",
        description=f"MECO, readers of English as a second language in {labs} "
        "labs, all reading the same 12 English texts in the session where they "
        "also read MECO's texts in their own language.",
        reading_note=_NO_WORDS_NOTE + _SCREEN_NOTES[release],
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
    _l2_dataset("l2_wave2", 16),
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
            "Trials and fixations add up the datasets' own counts. "
            "Readers and texts are not added up: the same texts recur across "
            "datasets, and a reader can be in more than one."
        ),
    ),
    link="https://meco-read.com",
    provides="Fixations with their recorded positions, and the word and line "
    "each is on. MECO publishes no word positions, so the text is not drawn. "
    "One dataset per language that native readers read (L1) "
    "and wave, and one per wave for readers of English as a second language (L2).",
    screen=MECO_CANVAS,
    screen_assumed=True,
    screen_of=_meco_screen,
    # The app's Trial ID is the headless one: reader + text.
    schemas=({}, MECO_FIX_SCHEMA),
    folder="data/MECO",
    folder_help="The folder to download MECO's fixation reports into. They stay "
    "there, so only the first load downloads them. All the MECO datasets "
    "can share it.",
    expected_files=_expected_files,
    cli_help="Load MECO, the Multilingual Eye-movement Corpus, from DIR, "
    "downloading the chosen release's OSF fixation report (30-52 MB) on "
    "first use. MECO publishes no word positions, so figures show the fixations "
    "without the text. A participant is MECO's uniform_id (e.g. he_1), a text one lab's "
    "rendering of one of the 12 texts (he-1), and a trial one participant "
    "reading one text, named <participant>-<item> (e.g. he_1-1). Choose the "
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
