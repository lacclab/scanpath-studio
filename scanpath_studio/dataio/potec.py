"""PoTeC, the Potsdam Textbook Corpus: its loader, and what the app says about
it (`POTEC`).

Jakobi et al. 2025, https://github.com/DiLi-Lab/PoTeC: 75 readers of German × 12
textbook texts. Fixations ship as one TSV per reader × text
(``reader0_b0_scanpath.tsv`` … 900 files), concatenated on load. Word boxes ship
once per text with no participant column, and are broadcast across readers
(``data.broadcast_stimulus_words``).

PoTeC publishes each fixation twice. The corrected files hold the character and
word it counts for, after a semi-automatic correction that moved some fixations
to a neighboring line, and no pixel coordinates. The uncorrected files hold the
recorded (x, y). The loader takes the reading from the corrected files and the
position from the uncorrected ones, joined on ``original_fixation_index``, so
every fixation is drawn where it was recorded.
"""

from __future__ import annotations

import io
import shutil
import zipfile
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from ..shared import progress
from ..shared.citation import CorpusCitation
from ..shared.constants import POTEC_CHOICE, POTEC_DEFAULT_DIR
from .corpus_spec import NamedReadings, PublicCorpus, PublicDataset
from .datasets import OsfFile, check_download_size, fetch_bytes, fetch_to_file

if TYPE_CHECKING:
    from ..api import ScanpathData

# PoTeC text p3 contains the German word "null" — pandas' default NA list
# would turn it into NaN (see the PoTeC README), so every PoTeC table is read
# with keep_default_na=False and this explicit list.
_POTEC_NA_VALUES = [
    "#N/A",
    "#N/A N/A",
    "#NA",
    "-1.#IND",
    "-1.#QNAN",
    "-NaN",
    "-nan",
    "1.#IND",
    "1.#QNAN",
    "<NA>",
    "N/A",
    "NA",
    "NaN",
    "None",
    "n/a",
    "nan",
    "",
]

_POTEC_TEXTS = [f"{domain}{i}" for domain in ("b", "p") for i in range(6)]

# OSF storage ids from the PoTeC repo's download_data_files.py, each pinned to
# one version.
_POTEC_OSF_RESOURCES = {
    "scanpaths": OsfFile("thgv2", 5, 9_796_046),
    "fixations": OsfFile("53zwb", 2, 6_456_542),
    "fixations_uncorrected": OsfFile("d8pyg", 2, 7_496_887),
    "reading_measures": OsfFile("g5jds", 6, 3_326_244),
}
#: The corrected per-trial files a load can read its fixations from, in order of
#: preference, and the files that hold where each was recorded.
_POTEC_FIXATION_SOURCES = ("scanpaths", "fixations")
_POTEC_POSITIONS = "fixations_uncorrected"
#: The AOI files come from the PoTeC repo itself — pinned to a commit,
#: not ``main``, for the same reason as the OSF versions above.
_POTEC_REPO_COMMIT = "46247ca2aea5876311acf6b59338880d0bf5449d"
_POTEC_RAW_URL = (
    f"https://raw.githubusercontent.com/DiLi-Lab/PoTeC/{_POTEC_REPO_COMMIT}/{{path}}"
)


def _read_potec_tsv(path: Path) -> pd.DataFrame:
    return pd.read_csv(
        path, sep="\t", keep_default_na=False, na_values=_POTEC_NA_VALUES
    )


def _download_archive(root: Path, name: str) -> None:
    """Fetch one of PoTeC's per-trial OSF archives into ``eyetracking_data/<name>``."""
    eyetracking_dir = root / "eyetracking_data" / name
    if any(eyetracking_dir.glob("*.tsv")):
        return
    pin = _POTEC_OSF_RESOURCES[name]
    print(f"Downloading PoTeC {name} from {pin.url} …")
    detail = f"PoTeC {name} archive"
    payload = fetch_bytes(pin.url, detail=detail)
    check_download_size(len(payload), pin, detail)
    target = root / "eyetracking_data"
    target.mkdir(parents=True, exist_ok=True)
    # Unpack into a staging folder and rename it into place only
    # when complete. A cancel mid-unpack would otherwise leave a partial
    # `scanpaths/` that `potec_present`'s "any .tsv" check accepts.
    staging = target / f".{name}.part"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            members = [
                m
                for m in archive.namelist()
                # The OSF zips carry macOS resource-fork cruft; keep only the
                # real per-trial TSVs.
                if m.startswith(f"{name}/") and m.endswith(".tsv")
            ]
            if not members:
                # Say what is wrong, not that the staging folder is missing.
                raise ValueError(
                    f"The PoTeC archive from {pin.url} holds no "
                    f"{name}/*.tsv files; its layout may have changed."
                )
            for index, member in enumerate(members, start=1):
                archive.extract(member, staging)
                progress.report(
                    index,
                    len(members),
                    unit="files",
                    detail="Unpacking the archive",
                )
        if eyetracking_dir.is_dir():
            # Holds no .tsv. `rmdir` refuses, naming it, if it holds other files.
            (eyetracking_dir / ".DS_Store").unlink(missing_ok=True)
            eyetracking_dir.rmdir()
        (staging / name).replace(eyetracking_dir)
    except zipfile.BadZipFile as exc:
        # A damaged archive — opened or extracted — is a data error
        # both ⬇ Download buttons report, not a raw traceback.
        raise ValueError(
            "The downloaded PoTeC archive is damaged; download it again."
        ) from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def download_potec(root: str | Path, *, fixation_source: str = "scanpaths") -> Path:
    """Download the PoTeC files :func:`load_potec` needs into ``root``.

    Fetches the per-trial eye-tracking archives (the corrected fixations, ~10 MB,
    and the uncorrected ones that hold their recorded positions, ~7 MB) from
    PoTeC's OSF repository and the 24 per-text AOI files (word boxes + character
    boxes) from the PoTeC GitHub repo. Skips anything already present, so it's
    safe to call repeatedly (and it's a no-op on a full clone of the PoTeC repo
    where ``download_data_files.py`` has been run with
    ``--fixations_uncorrected``).

    ``fixation_source`` is ``"scanpaths"`` (default; temporally ordered
    fixations with word indices) or ``"fixations"``.
    """
    if fixation_source not in _POTEC_FIXATION_SOURCES:
        raise ValueError(
            f"fixation_source must be one of {sorted(_POTEC_FIXATION_SOURCES)}, "
            f"got {fixation_source!r}"
        )
    root = Path(root)
    for archive in (fixation_source, _POTEC_POSITIONS):
        _download_archive(root, archive)

    for text_id in _POTEC_TEXTS:
        for rel in (
            f"stimuli/word_aoi_texts/word_aoi_{text_id}.tsv",
            f"stimuli/aoi_texts/{text_id}.ias",
        ):
            dest = root / rel
            if dest.is_file():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            url = _POTEC_RAW_URL.format(path=rel)
            print(f"Downloading {url} …")
            # Write to a temp file and atomically rename into place, so an
            # interrupted fetch never leaves a truncated AOI file that
            # `dest.is_file()` / `potec_present` would then treat as complete —
            # mirroring download_onestop.
            fetch_to_file(url, dest, detail=f"AOI file {rel.rsplit('/', 1)[-1]}")
    return root


def potec_present(root: str | Path) -> bool:
    """True when ``root`` already holds the full PoTeC corpus a load needs.

    The app loads *every* text, so this requires the per-text word + character
    AOI files for **all** texts (exactly what :func:`download_potec` fetches),
    plus the corrected fixations and the uncorrected ones that hold their
    recorded positions. A lenient "any AOI file" check would
    pass a partial tree and then crash mid-load (`_potec_words` raises on the
    first missing text) with no way to recover; requiring all of them instead
    lets the app offer the Download button, which self-heals the gap. Cheap
    (path stats only), so the status shows without reading any CSV."""
    root = Path(root)
    base = root / "eyetracking_data"

    def populated(name: str) -> bool:
        return any((base / name).glob("*.tsv"))

    has_fixations = any(map(populated, _POTEC_FIXATION_SOURCES))
    word_dir = root / "stimuli" / "word_aoi_texts"
    char_dir = root / "stimuli" / "aoi_texts"
    has_all_aoi = all(
        (word_dir / f"word_aoi_{text_id}.tsv").is_file()
        and (char_dir / f"{text_id}.ias").is_file()
        for text_id in _POTEC_TEXTS
    )
    return has_fixations and populated(_POTEC_POSITIONS) and has_all_aoi


def potec_files(root: str | Path) -> list[Path]:
    """The files of PoTeC's that :func:`download_potec` writes, as ``root`` holds them now.

    The per-trial eye-tracking files of either fixation source and the per-text
    AOI files — what a load reads, and all a delete of the download may touch:
    anything else in the folder is not PoTeC's to remove.
    """
    root = Path(root)
    files = [
        path
        for source in _POTEC_OSF_RESOURCES
        for path in sorted((root / "eyetracking_data" / source).glob("*.tsv"))
    ]
    for text_id in _POTEC_TEXTS:
        for rel in (
            f"stimuli/word_aoi_texts/word_aoi_{text_id}.tsv",
            f"stimuli/aoi_texts/{text_id}.ias",
        ):
            if (root / rel).is_file():
                files.append(root / rel)
    return files


def _potec_words(root: Path, texts: Iterable[str]) -> pd.DataFrame:
    """Stimulus-level word table: one row per word per text, with boxes.

    PoTeC keys the text id in the AOI *filename* only; it becomes a regular
    ``text_id`` column here. Line indices come from the character-level
    ``.ias`` files (the word AOI files don't carry them) via the lines' y
    positions."""
    frames = []
    for text_id in texts:
        path = root / "stimuli" / "word_aoi_texts" / f"word_aoi_{text_id}.tsv"
        if not path.is_file():
            raise FileNotFoundError(
                f"PoTeC word AOI file not found: {path} — pass download=True "
                "or run PoTeC's download_data_files.py in a repo clone."
            )
        words = _read_potec_tsv(path)
        words["text_id"] = text_id

        ias = _read_potec_ias(root, text_id)
        # Character boxes on the same text line share start_y, so the char
        # AOIs give an exact y → line lookup for the word boxes.
        y_to_line = ias.drop_duplicates("start_y").set_index("start_y")["line"]
        words["line"] = words["start_y"].map(y_to_line)
        frames.append(words)
    return pd.concat(frames, ignore_index=True)


def _read_potec_ias(root: Path, text_id: str) -> pd.DataFrame:
    path = root / "stimuli" / "aoi_texts" / f"{text_id}.ias"
    if not path.is_file():
        raise FileNotFoundError(
            f"PoTeC character AOI file not found: {path} — pass download=True "
            "or run PoTeC's download_data_files.py in a repo clone."
        )
    return _read_potec_tsv(path)


def _with_recorded_positions(fixations: pd.DataFrame, recorded: Path) -> pd.DataFrame:
    """One trial's corrected fixations with the ``x`` / ``y`` recorded for each.

    PoTeC's correction drops some fixations and renumbers the rest, and
    ``original_fixation_index`` keeps the number each had in the uncorrected
    file. The correction moves a fixation to another character, never its
    recorded position."""
    if not recorded.is_file():
        raise FileNotFoundError(
            f"PoTeC's recorded fixation positions not found: {recorded} — pass "
            "download=True, or run PoTeC's download_data_files.py "
            "--fixations_uncorrected in a repo clone. If the folder holds other "
            "readers' files, delete it first: only a missing one is downloaded."
        )
    positions = _read_potec_tsv(recorded).rename(
        columns={
            "fixation_index": "original_fixation_index",
            "fixation_position_x": "x",
            "fixation_position_y": "y",
        }
    )[["original_fixation_index", "x", "y"]]
    located = fixations.merge(
        positions, on="original_fixation_index", how="left", validate="many_to_one"
    )
    located["character_aoi"] = located["aoi"]
    located["position_source"] = np.where(
        located["x"].notna() & located["y"].notna(), "recorded", "unknown"
    )
    return located


def _potec_fixations(
    root: Path,
    texts: Iterable[str],
    readers: Iterable[Any] | None = None,
) -> pd.DataFrame:
    """Concatenated per-trial fixation files, each fixation where it was recorded.

    Prefers ``eyetracking_data/scanpaths/`` (fixations in temporal order, with
    word indices) and falls back to ``eyetracking_data/fixations/``. Each
    fixation's (x, y) comes from its row in ``fixations_uncorrected/``."""
    base = root / "eyetracking_data"
    source = next((s for s in _POTEC_FIXATION_SOURCES if (base / s).is_dir()), None)
    if source is None:
        raise FileNotFoundError(
            f"No PoTeC fixation data under {base} — expected a 'scanpaths' or "
            "'fixations' folder. Pass download=True, or run PoTeC's "
            "download_data_files.py in a repo clone."
        )
    suffix = "scanpath" if source == "scanpaths" else "fixations"

    reader_set = None if readers is None else {str(r) for r in readers}
    # Gather the files first, so the card can say "312 of 900 files".
    jobs: list[tuple[Path, Path]] = []
    for text_id in texts:
        for path in sorted((base / source).glob(f"reader*_{text_id}_{suffix}.tsv")):
            reader_id = path.stem.removeprefix("reader").split("_")[0]
            if reader_set is not None and reader_id not in reader_set:
                continue
            recorded = (
                base
                / _POTEC_POSITIONS
                / f"reader{reader_id}_{text_id}_uncorrected_fixations.tsv"
            )
            jobs.append((path, recorded))
    # "0 of N" before the first file, so a gated card is armed from the
    # start — a report only after each file would hide the first one.
    progress.report(0, len(jobs), unit="files")
    frames = []
    for index, (path, recorded) in enumerate(jobs, start=1):
        frames.append(_with_recorded_positions(_read_potec_tsv(path), recorded))
        progress.report(index, len(jobs), unit="files")
    if not frames:
        raise FileNotFoundError(
            f"No PoTeC fixation files matched the requested readers/texts "
            f"under {base / source}."
        )
    return pd.concat(frames, ignore_index=True, sort=False)


# Column mappings from the raw PoTeC frames to the canonical schema. Explicit
# (rather than relying on auto-detection) so the loader stays stable even if
# PoTeC adds columns. No participant on words: the word boxes are
# stimulus-level and get broadcast across readers. Shared by load_potec and
# the app's PoTeC data source, which declares them over its auto-detection.
#
# A trial is one reader's reading of one text, so the fixations' Trial ID is
# the composite ``reader_id`` + ``text_id`` (``"0_b0"``): the text name alone
# repeats across all 75 readers. The word boxes stay keyed by text, and each
# reading finds its text's boxes through the Text ID both tables map.
POTEC_WORD_SCHEMA = dict(
    participant=None,
    trial="text_id",
    text_id="text_id",
    word_id="aoi",
    text="word",
    line="line",
    left="start_x",
    right="end_x",
    top="start_y",
    bottom="end_y",
)
POTEC_FIX_SCHEMA = dict(
    participant="reader_id",
    trial=["reader_id", "text_id"],
    text_id="text_id",
    duration="fixation_duration",
    x="x",
    y="y",
    fixation_id="fixation_index",
    word_id="word_index_in_text",
)

# PoTeC presentation monitor (DELL P2210, 60 Hz). Pass as ``canvas_size`` to
# plot_scanpath for true-to-scale rendering.
POTEC_MONITOR = (1680, 1050)


def potec_raw_frames(
    root: str | Path,
    *,
    readers: Iterable[Any] | None = None,
    texts: Iterable[str] | None = None,
    download: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) PoTeC ``(words, fixations)`` frames.

    Same inputs as :func:`load_potec`, but returns the frames *before* schema
    normalization — for callers that run their own auto-detection / column
    mapping (e.g. the Streamlit app's PoTeC data source). Word boxes are
    stimulus-level (one row per word per text, ``text_id`` column, no
    participant); fixations carry the ``x``/``y`` recorded for each. Use
    :func:`load_potec` for the normalized, ready-to-plot frames.
    """
    root = Path(root)
    if download:
        download_potec(root)
    texts = list(texts) if texts is not None else list(_POTEC_TEXTS)
    unknown = sorted(set(texts) - set(_POTEC_TEXTS))
    if unknown:
        raise ValueError(f"Unknown PoTeC text ids: {unknown} (valid: {_POTEC_TEXTS})")
    return _potec_words(root, texts), _potec_fixations(root, texts, readers)


def load_potec(
    root: str | Path,
    *,
    readers: Iterable[Any] | None = None,
    texts: Iterable[str] | None = None,
    download: bool = False,
    names: str = "source",
) -> ScanpathData:
    """Load PoTeC as normalized ``(words, fixations)`` frames, ready to plot.

    A participant is a PoTeC reader id, as a string. A trial is one reader's reading of
    one text, ``<reader>_<text>`` (``"0_b0"``), and its ``text_id`` is the text:
    ``b0``–``b5`` are biology, ``p0``–``p5`` physics. The full corpus is 75 participants × 12
    texts = 900 trials.

    PoTeC's monitor was 1680×1050 (DELL P2210, 60 Hz). Pass that as ``canvas_size`` to
    [`plot_scanpath`][scanpath_studio.api.plot_scanpath] for true-to-scale rendering.

    Args:
        root: A clone of the PoTeC repository with its eye-tracking data downloaded, or
            any folder to download into.
        readers: Load only these readers (``[0, 1]``).
        texts: Load only these texts (``["b0", "p3"]``).
        download: Fetch the files the load needs into ``root`` on first use, about 17
            MB.
        names: ``"source"`` for PoTeC's own column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names.

    Examples:
        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_potec("data/PoTeC", readers=[0], texts=["b0"])
        fig = sps.plot_scanpath(words, fixations, "0", "0_b0", canvas_size=(1680, 1050))
        ```
    """
    words_raw, fixations_raw = potec_raw_frames(
        root, readers=readers, texts=texts, download=download
    )

    return normalize_potec(words_raw, fixations_raw, names=names)


def normalize_potec(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, *, names: str
) -> ScanpathData:
    from .. import api

    return api.load_scanpath_data(
        words=words_raw,
        fixations=fixations_raw,
        word_schema=dict(POTEC_WORD_SCHEMA),
        fixation_schema=dict(
            POTEC_FIX_SCHEMA,
            word_id=(
                "word_index_in_text"
                if "word_index_in_text" in fixations_raw.columns
                else None
            ),
        ),
        names=names,
    )


_EXPECTED_FILES = """\
**Expected layout**: a clone of
[DiLi-Lab/PoTeC](https://github.com/DiLi-Lab/PoTeC) with its data files, or a
folder that **Download** fills:
```
<dir>/
├─ eyetracking_data/
│  ├─ scanpaths/              # per-trial fixation TSVs (or fixations/)
│  │  └─ *.tsv
│  └─ fixations_uncorrected/  # where each fixation was recorded
│     └─ *.tsv
└─ stimuli/
   ├─ word_aoi_texts/         # word boxes, one file per text
   │  └─ word_aoi_<text>.tsv   (texts b0–b5, p0–p5)
   └─ aoi_texts/              # character AOIs, one file per text
      └─ <text>.ias
```
"""


def _narrow(readings: NamedReadings) -> dict[str, Any]:
    """The readers and texts named: a trial is a reader and a text
    (``0_b0``)."""
    from .data import split_composite_id

    texts = {split_composite_id(trial)[-1] for trial in readings.trials}
    return {
        "readers": list(readings.participants) or None,
        "texts": sorted(texts) or None,
    }


POTEC = PublicCorpus(
    key="potec",
    short="PoTeC",
    datasets=(
        PublicDataset(
            choice=POTEC_CHOICE,
            short="PoTeC",
            language="German",
            size="75 participants · 12 texts",
            description="Potsdam Textbook Corpus: German experts and novices "
            "reading biology and physics textbook passages.",
            # `is_fixation_adjusted` marks 22,218 of the 404,420 fixations.
            reading_note="Fixations are drawn where they were recorded. PoTeC's "
            "correction reassigned about 5% of them, often to a neighboring line, "
            "so those can sit away from the word they count for.",
            published_counts={
                "Participants": 75,
                "Texts": 12,
                "Trials": 900,
                "Words": 142125,
                "Fixations": 404420,
            },
            published_counts_source=(
                "PoTeC's README for participants, texts and trials. Words and "
                "fixations were measured from the released corpus."
            ),
            # The two OSF archives, extracted, and the AOI files from its repository.
            download_size="~72 MB",
        ),
    ),
    link="https://github.com/DiLi-Lab/PoTeC",
    provides="Fixations and word boxes.",
    citation=CorpusCitation(
        key="jakobi2025potec",
        name="PoTeC",
        authors=(
            ("Deborah N.", "Jakobi"),
            ("Thomas", "Kern"),
            ("David R.", "Reich"),
            ("Patrick", "Haller"),
            ("Lena A.", "Jäger"),
        ),
        title="PoTeC: A German naturalistic eye-tracking-while-reading corpus",
        year=2025,
        journal="Behavior Research Methods",
        volume=57,
        number=8,
        pages="211",
        doi="10.3758/s13428-024-02536-8",
    ),
    screen=POTEC_MONITOR,
    # The app's Trial ID is the headless one: reader + text, not the text name
    # every reader shares.
    schemas=(POTEC_WORD_SCHEMA, POTEC_FIX_SCHEMA),
    folder=POTEC_DEFAULT_DIR,
    folder_help="The folder that holds the PoTeC files, or that **Download** "
    "fills. A clone of github.com/DiLi-Lab/PoTeC works.",
    expected_files=lambda: _EXPECTED_FILES,
    cli_help="Load the PoTeC corpus (DiLi-Lab/PoTeC) from DIR, downloading "
    "the files it needs (~72 MB) on first use. It has 75 participants, "
    "with IDs between 0 and 105 (--list-trials shows them). A trial is one "
    "participant reading one text, named <participant>_<text> (e.g. 0_b0). "
    "The texts are b0–b5 and p0–p5.",
    narrow=_narrow,
)
