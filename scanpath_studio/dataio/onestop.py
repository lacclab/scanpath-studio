"""OneStop Eye Movements: its loader, and what the app says about it (`ONESTOP`).

Berzak et al. 2025, https://github.com/lacclab/OneStop-Eye-Movements: 360
participants reading English articles. Distributed on OSF as interest-area
(word) and fixation reports, split by reading **regime** and by trial **part**
(which screen of a trial: title, question preview, paragraph, questions,
answers, QA, feedback). The generic auto-detect → normalize pipeline handles
every part with no part-specific column mapping, so this loader only fetches,
reads, and folds the part into the trial identity when it loads several, so the
parts don't collide. The app offers one dataset per regime.

Two **variants**:

* ``public``: the OSF release, downloaded on demand.
* ``lacclab``: a lab-processed local export with about 40 more derived columns
  (``unique_paragraph_id``, span indices, normalized dwell, …). It is a superset
  of the public schema, so it flows through the same pipeline, and its
  ``unique_paragraph_id`` wins in normalization. It has no download.

Distinct from the env-var "OneStop (local export)" source
(``data.load_onestop_server_bundle``), which serves a lacclab export via
``$ONESTOP_DATA_DIR`` and its per-pid shards for review-app deep links.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from ..shared import progress
from ..shared.citation import CorpusCitation
from ..shared.constants import (
    DEMO_CHOICE,
    ONESTOP_CHOICE,
    ONESTOP_PUBLIC_DEFAULT_DIR,
    ONESTOP_REGIME_CHOICES,
    ONESTOP_REGIME_LABELS,
    ONESTOP_REGIME_SOURCE_TOKENS,
)
from .corpus_spec import CorpusFamily, LoaderOption, PublicCorpus, PublicDataset
from .datasets import (
    OsfFile,
    check_download_size,
    fetch_to_file,
    report_missing_screens,
)
from .multipart import COMBINED_SCREEN

if TYPE_CHECKING:
    from ..api import ScanpathData

_LOGGER = logging.getLogger(__name__)

#: OneStop's presentation monitor, which the sample data (a OneStop subset)
#: shares: Berzak et al. 2025, Sci Data 12:1995, Methods → Apparatus, a Dell
#: U2715H at 2560 px × 1440 px over a 597 mm × 336 mm display area. Every
#: lookup of a OneStop-derived source's screen reads it from here.
ONESTOP_MONITOR = (2560, 1440)


#: Every OneStop report is at OSF version 1 (2025-05-28); id → size in bytes,
#: the pin `download_onestop` checks against.
_ONESTOP_OSF_VERSION = 1
_ONESTOP_OSF_SIZES = {
    # all-regimes full release, interest areas
    "u7f9b": 8_287_933,
    "zn473": 23_885_174,
    "zhywq": 397_501_066,
    "tcv9h": 43_745_513,
    "q3shp": 130_794_114,
    "3j8av": 151_191_442,
    "t6n8v": 12_472_761,
    # all-regimes full release, fixations
    "uwz2e": 17_724_147,
    "7a3md": 41_597_351,
    "tbxdc": 597_284_698,
    "cmx6k": 64_566_806,
    "ax4md": 185_658_405,
    "fg7se": 207_300_032,
    "e76vz": 25_763_786,
    # per-regime Paragraph reports
    "xkgfz": 177_291_322,
    "ne4az": 288_349_184,
    "yxzte": 165_756_770,
    "bznfk": 245_787_943,
    "dwfk4": 28_875_267,
    "83ctd": 36_529_359,
    "ygjup": 25_606_136,
    "paqn8": 26_657_407,
}

# The seven trial parts (interest periods), in presentation order. Each maps to
# one interest-area + one fixation OSF report in the ``onestop-full`` release
# (all-regimes). Paragraph is the reading passage; the others are the surrounding
# screens (title, the pre/post question, its four answers, the correctness
# feedback) — except QA, which is not a screen: it is the Questions and Answers
# interest periods taken together (the corpus gives its page as "3+4"), so its
# fixations are theirs again. All share the Paragraph report schema
# (IA_LEFT/RIGHT/TOP/BOTTOM boxes, IA_LABEL word text, per-word reading measures),
# so every part renders as a scanpath. Keep the display order = presentation order.
ONESTOP_PARTS: tuple[str, ...] = (
    "Title",
    "Question_Preview",
    "Paragraph",
    "Questions",
    "Answers",
    "QA",
    "Feedback",
)
ONESTOP_DEFAULT_PARTS: tuple[str, ...] = ("Paragraph",)

# OSF ids for the all-regimes **full** release (every part), from the OneStop
# repo's download_data_files.py "onestop-full" group. kind → part → OSF id.
_ONESTOP_FULL_OSF = {
    "ia": {
        "Title": "u7f9b",
        "Question_Preview": "zn473",
        "Paragraph": "zhywq",
        "Questions": "tcv9h",
        "Answers": "q3shp",
        "QA": "3j8av",
        "Feedback": "t6n8v",
    },
    "fixations": {
        "Title": "uwz2e",
        "Question_Preview": "7a3md",
        "Paragraph": "tbxdc",
        "Questions": "cmx6k",
        "Answers": "ax4md",
        "QA": "fg7se",
        "Feedback": "e76vz",
    },
}

# OSF ids for the per-regime **Paragraph-only** releases (the four reading
# regimes each ship just the paragraph reports, filtered to that regime), from
# the "ordinary"/"information_seeking"/"repeated"/"information_seeking_repeated"
# groups. regime → kind → OSF id. Only the Paragraph part is regime-split on OSF;
# the other parts come from the all-regimes full release (see _ONESTOP_FULL_OSF).
_ONESTOP_REGIMES = {
    "ordinary": dict(ia="xkgfz", fixations="ne4az"),
    "information_seeking": dict(ia="yxzte", fixations="bznfk"),
    "repeated": dict(ia="dwfk4", fixations="83ctd"),
    "information_seeking_repeated": dict(ia="ygjup", fixations="paqn8"),
}

ONESTOP_VARIANTS = ("public", "lacclab")

# What makes a trial belong to a regime, as the corpus records it on
# every report — ``(question_preview, repeated_reading_trial)``. The per-regime
# Paragraph files are exactly these slices (checked against the OSF ordinary
# file: every row is ``(False, False)``), and the all-regimes reports of the
# other parts carry the same two columns, so they are cut to the regime by the
# same rule instead of handing every regime's trials to each one.
_ONESTOP_REGIME_FLAGS: dict[str, tuple[bool, bool]] = {
    "ordinary": (False, False),
    "information_seeking": (True, False),
    "repeated": (False, True),
    "information_seeking_repeated": (True, True),
}
_ONESTOP_REGIME_COLUMNS: tuple[str, ...] = (
    "question_preview",
    "repeated_reading_trial",
)


def onestop_regime_parts(regime: str) -> list[str]:
    """Every screen a reader in ``regime`` saw, in presentation order.

    The parts other than QA, and of those the question-preview screen only for
    the information-seeking regimes — its report holds no trial of the others,
    so loading it there would download a file to keep none of it. QA is left
    out: it is a separate download that shows the Questions and Answers screens
    again as one interest period. ``parts`` still loads it on request, marked
    as a combined screen (`multipart.COMBINED_SCREEN`) beside either of them.
    """
    if regime not in _ONESTOP_REGIME_FLAGS:
        raise ValueError(
            f"regime must be one of {sorted(_ONESTOP_REGIME_FLAGS)}, got {regime!r}"
        )
    preview, _ = _ONESTOP_REGIME_FLAGS[regime]
    return [
        p for p in ONESTOP_PARTS if p != "QA" and (preview or p != "Question_Preview")
    ]


def _keep_onestop_regime(frame: pd.DataFrame, regime: str) -> pd.DataFrame:
    """The rows of an all-regimes report that belong to ``regime``.

    A frame without the two flag columns is returned untouched: there is
    nothing to tell its regimes apart by.
    """
    from . import data

    if not set(_ONESTOP_REGIME_COLUMNS) <= set(frame.columns):
        return frame
    preview, repeated = _ONESTOP_REGIME_FLAGS[regime]
    mask = (data.coerce_flag(frame["question_preview"]) == preview) & (
        data.coerce_flag(frame["repeated_reading_trial"]) == repeated
    )
    return frame.loc[mask].reset_index(drop=True)


def _onestop_osf_resource(kind: str, part: str, regime: str) -> str | None:
    """OSF id for a (kind, part, regime), or None when not published.

    Paragraph is regime-split (four separate downloads); every other part only
    exists in the all-regimes full release, so it uses the full-release id
    regardless of regime."""
    if part == "Paragraph" and regime in _ONESTOP_REGIMES:
        return _ONESTOP_REGIMES[regime].get(kind)
    return _ONESTOP_FULL_OSF.get(kind, {}).get(part)


def onestop_report_path(
    root: Path, kind: str, regime: str, part: str = "Paragraph"
) -> Path:
    """Local path of a public-variant OneStop report CSV.zip.

    Paragraph uses the ``<kind>_Paragraph_<regime>.csv.zip`` name
    (per-regime download). Other parts are all-regimes, so they use
    ``<kind>_<Part>.csv.zip`` (matching the OSF full-release filenames)."""
    if part == "Paragraph":
        return root / f"{kind}_Paragraph_{regime}.csv.zip"
    return root / f"{kind}_{part}.csv.zip"


def _onestop_lacclab_report_path(root: Path, kind: str, part: str) -> Path:
    """Local path of a lacclab-variant OneStop report CSV.zip.

    The lacclab export names files plainly by part (no regime suffix) — e.g.
    ``ia_Paragraph.csv.zip`` / ``fixations_Paragraph.csv.zip`` — since a lacclab
    export folder holds one regime's reports."""
    return root / f"{kind}_{part}.csv.zip"


def _onestop_part_paths(
    root: Path, kind: str, regime: str, part: str, variant: str
) -> Path:
    """Dispatch to the public or lacclab path convention for one report."""
    if variant == "lacclab":
        return _onestop_lacclab_report_path(root, kind, part)
    return onestop_report_path(root, kind, regime, part)


#: What the download progress calls each OneStop report kind.
_ONESTOP_REPORT_NAMES = {"ia": "interest-area", "fixations": "fixation"}


def _normalize_onestop_parts(parts: Iterable[str] | None) -> list[str]:
    """Validate + order a requested parts selection (defaults to Paragraph)."""
    if not parts:
        return list(ONESTOP_DEFAULT_PARTS)
    requested = {str(p) for p in parts}
    unknown = sorted(requested - set(ONESTOP_PARTS))
    if unknown:
        raise ValueError(
            f"Unknown OneStop parts: {unknown} (valid: {list(ONESTOP_PARTS)})"
        )
    # Keep presentation order regardless of how they were passed.
    return [p for p in ONESTOP_PARTS if p in requested]


def onestop_present(
    root: str | Path,
    *,
    regime: str = "ordinary",
    parts: Iterable[str] | None = None,
    variant: str = "public",
) -> bool:
    """True when ``root`` holds the IA + fixation reports for every chosen part.

    Lets the app show a *found vs. download* status before any (large) read.
    ``variant`` selects the file-name convention (public OSF vs lacclab local)."""
    root = Path(root)
    for part in _normalize_onestop_parts(parts):
        for kind in ("ia", "fixations"):
            if not _onestop_part_paths(root, kind, regime, part, variant).is_file():
                return False
    return True


def onestop_files(
    root: str | Path, *, regime: str = "ordinary", parts: Iterable[str] | None = None
) -> list[Path]:
    """The OSF reports of a regime and its parts that ``root`` holds now.

    Exactly the files :func:`download_onestop` writes for them, so a folder
    that also holds a lab export or anything else gives up only these. Every
    part but Paragraph comes from the all-regimes release, so those files are
    the same for every regime that loads that part.
    """
    root = Path(root)
    return [
        path
        for part in _normalize_onestop_parts(parts)
        for kind in ("ia", "fixations")
        if (path := onestop_report_path(root, kind, regime, part)).is_file()
    ]


def onestop_download_bytes(regimes: Iterable[str]) -> int:
    """What :func:`download_onestop` fetches for every part of ``regimes``, in
    bytes, by the pinned sizes. A report two regimes share counts once."""
    resources = {
        resource
        for regime in regimes
        for part in onestop_regime_parts(regime)
        for kind in ("ia", "fixations")
        if (resource := _onestop_osf_resource(kind, part, regime)) is not None
    }
    return sum(_ONESTOP_OSF_SIZES[resource] for resource in resources)


def download_onestop(
    root: str | Path,
    *,
    regime: str = "ordinary",
    parts: Iterable[str] | None = None,
) -> Path:
    """Download a OneStop regime + parts' IA + fixation reports into ``root``.

    Fetches the two CSV.zip reports for each chosen ``part`` from OneStop's OSF
    release into ``root``, skipping any already present, so it's safe to call
    repeatedly. The reports are large (tens to hundreds of MB each); caching them
    on disk means only the first load pays the download.

    ``regime`` is one of ``ordinary``, ``information_seeking``, ``repeated``,
    ``information_seeking_repeated``. ``parts`` is any subset of
    ``Title / Question_Preview / Paragraph / Questions / Answers / QA /
    Feedback`` (default: just Paragraph). Only Paragraph is regime-split on OSF;
    the other parts come from the all-regimes full release.

    (Download is a *public*-variant operation — the lacclab variant is a local
    export with no download URL.)
    """
    if regime not in _ONESTOP_REGIMES:
        raise ValueError(
            f"regime must be one of {sorted(_ONESTOP_REGIMES)}, got {regime!r}"
        )
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for part in _normalize_onestop_parts(parts):
        for kind in ("ia", "fixations"):
            dest = onestop_report_path(root, kind, regime, part)
            if dest.is_file():
                continue
            resource = _onestop_osf_resource(kind, part, regime)
            if resource is None:
                continue
            pin = OsfFile(resource, _ONESTOP_OSF_VERSION, _ONESTOP_OSF_SIZES[resource])
            print(f"Downloading OneStop {regime} {part} {kind} report from {pin.url} …")
            # Write to a temp file and atomically rename into place, so an
            # interrupted write (killed process / full disk) never leaves a
            # truncated .csv.zip that `dest.is_file()` would then skip forever —
            # forcing a manual delete. The reports are large, so the window is real.
            detail = f"{part} {_ONESTOP_REPORT_NAMES[kind]} report"
            fetch_to_file(pin.url, dest, detail=detail)
            try:
                check_download_size(dest.stat().st_size, pin, detail)
            except OSError:
                dest.unlink(missing_ok=True)
                raise
    return root


# The public OSF release ships **no** ``unique_paragraph_id``, so the only
# text identity on its reports is ``paragraph_id`` — the paragraph's index
# *within its article*, 1..7. On its own that would make paragraph 3 of
# article 1 and paragraph 3 of article 27 the same text.
# So compose the ids the corpus's own tooling writes, in the same field order
# ``update_sample_data.add_unique_ids`` uses for the bundled demo. The demo is a
# subset of this corpus, so a trial must not change identity depending on which
# of the two was opened. The level is part of the *text* id there, and stays
# one here: OneStop's Advanced and Elementary renderings of a paragraph are
# different texts, not two views of one.
_ONESTOP_PARAGRAPH_ID_PARTS: tuple[str, ...] = (
    "article_batch",
    "article_id",
    "paragraph_id",
    "difficulty_level",
)
_ONESTOP_TRIAL_ID_PARTS: tuple[str, ...] = ("participant_id", "repeated_reading_trial")
#: Every source column the composition needs — handed to the planned read so
#: narrowing it can never quietly cost us the ids.
_ONESTOP_ID_COLUMNS: tuple[str, ...] = (
    _ONESTOP_PARAGRAPH_ID_PARTS + _ONESTOP_TRIAL_ID_PARTS
)


def compose_onestop_ids(frame: pd.DataFrame, *, mixed: bool = False) -> pd.DataFrame:
    """Give an OneStop report the ``unique_paragraph_id`` / ``unique_trial_id``
    the public release omits.

    Each id is composed only when the frame does not already carry it: the
    lacclab export ships its own ``unique_paragraph_id`` (in its own field
    order), and that is the publisher's identity — the trial id is composed
    *under* it rather than over it. A frame missing any of the composing
    columns is returned untouched: there is nothing to invent an id from.
    """
    columns = set(frame.columns)
    if "unique_paragraph_id" not in columns:
        if not set(_ONESTOP_PARAGRAPH_ID_PARTS) <= columns:
            return frame
        frame = frame.copy()
        frame["unique_paragraph_id"] = _join_ids(frame, _ONESTOP_PARAGRAPH_ID_PARTS)
    if "unique_trial_id" not in columns:
        if not set(_ONESTOP_TRIAL_ID_PARTS) <= columns:
            return frame
        frame = frame.copy()
        fields = ["participant_id", "unique_paragraph_id"]
        if mixed:
            # Use the supplied field, selected once for every report. Never
            # name a trial after its row order in one of the files.
            from .data import coerce_flag

            frame["repeated_reading_trial"] = coerce_flag(
                frame["repeated_reading_trial"]
            )
            fields.insert(1, "repeated_reading_trial")
        trial = _join_ids(frame, fields)
        frame["unique_trial_id"] = trial
    return frame


def _join_ids(frame: pd.DataFrame, columns: Iterable[str]) -> pd.Series:
    """``"_"``-joined string form of ``columns`` — one composed id per row.

    Each part goes through ``stable_id``, not a plain ``.astype(str)``
    — several of OneStop's own id components (``paragraph_id``, ``article_id``)
    are whole numbers, and one blank cell anywhere else in that CSV column is
    enough for pandas to read the whole thing as ``float64``. Left uncorrected
    here, the composed id would embed a ``.0`` that a plain string column on
    the other side of a join never has.
    """
    from . import data

    parts = [data.stable_id(frame[column]) for column in columns]
    joined = parts[0]
    for part in parts[1:]:
        joined = joined + "_" + part
    return joined


def _read_onestop_part(
    root: Path, kind: str, regime: str, part: str, variant: str
) -> pd.DataFrame:
    """Read one part's report and stamp a ``part`` column onto it."""
    from . import data

    path = _onestop_part_paths(root, kind, regime, part, variant)
    if not path.is_file():
        raise FileNotFoundError(
            f"OneStop {regime} {part} {kind} report not found: {path} — pass "
            "download=True to fetch it from OSF (public variant), or point at a "
            "folder holding the lacclab reports."
        )
    # Read via data.read_mapped_table (not pd.read_csv directly): the OSF
    # .csv.zip archives wrap the CSV alongside macOS __MACOSX resource-fork
    # entries, which pandas' zip reader rejects ("Multiple files found in ZIP").
    # read_table's zip path filters that cruft and reads with low_memory=False —
    # and the planned read parses only the columns normalization keeps,
    # which is most of what a multi-gigabyte report costs.
    frame = data.read_mapped_table(
        path,
        kind="words" if kind == "ia" else "fixations",
        filter_fields=_ONESTOP_ID_COLUMNS + _ONESTOP_REGIME_COLUMNS,
    )
    # Only Paragraph is regime-split on OSF; every other public part
    # holds all four regimes' trials, so cut it to the one asked for.
    if variant == "public" and part != "Paragraph":
        frame = _keep_onestop_regime(frame, regime)
    frame["part"] = part
    if part == "QA" and kind == "ia":
        frame = one_box_per_word(frame)
    return frame


def one_box_per_word(words: pd.DataFrame) -> pd.DataFrame:
    """The QA interest-area report with each word of a reading once.

    That report lists the question's words twice under the same ``IA_ID`` and in
    the same place, once for the question alone and once for the question beside
    its answers. The first row holds the measures over the whole period and the
    second holds zeros, so the first is kept. The report's own row order decides."""
    names = ("participant_id", *_ONESTOP_ID_COLUMNS, "unique_paragraph_id", "IA_ID")
    keys = [name for name in names if name in words.columns]
    if "IA_ID" not in keys:
        return words
    return words.drop_duplicates(keys).reset_index(drop=True)


#: The parts QA covers again as one screen.
_ONESTOP_QA_PARTS = ("Questions", "Answers")


def onestop_parts_as_screens(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Make each part a *screen* of its trial, in presentation order.

    Every part of a reading shares its ``unique_trial_id`` — the title, the
    passage and the question screens are one trial, shown one after another —
    so the trial is left whole and the part is its screen: the ``part`` column
    is auto-detected as ``screen_id`` (`data_fields.SCREEN_ID_CANDIDATES`), and
    ``screen_index`` numbers the screens a trial *has* 1..N in `ONESTOP_PARTS`
    order. Per trial, because the Screen picker reads it as "n of N": not every
    reading has every part (only an article's first paragraph has a title
    screen, only the information-seeking regimes a question preview), and a
    fixed per-part number would read "3 of 6" on the second screen. Words and
    fixations are numbered from the screens both hold, so the two agree. Each
    screen keeps its own coordinate space and word boxes (`multipart.py`). A
    frame without the ``part`` / ``unique_trial_id`` columns is returned
    untouched.

    QA beside the Questions or Answers screen of the same reading holds
    fixations that screen has too, so those rows are marked
    ``combined_screen`` (`multipart.COMBINED_SCREEN`) and whatever adds screens
    up leaves them out. The column is there only when some reading has such a
    screen.
    """
    keys = ["participant_id", "unique_trial_id"]
    needed = {*keys, "part"}
    if words.empty or not needed <= set(words.columns):
        return words, fixations
    order = {part: index for index, part in enumerate(ONESTOP_PARTS)}
    screens = words[[*keys, "part"]].drop_duplicates().astype(str)
    screens["_order"] = screens["part"].map(order)
    screens = screens.sort_values([*keys, "_order"], kind="stable")
    screens["screen_index"] = screens.groupby(keys, sort=False).cumcount() + 1
    screens = screens.drop(columns="_order")
    separate = screens["part"].isin(_ONESTOP_QA_PARTS)
    shown_apart = separate.groupby([screens[key] for key in keys]).transform("any")
    screens[COMBINED_SCREEN] = screens["part"].eq("QA") & shown_apart
    stamped = ["screen_index"]
    if screens[COMBINED_SCREEN].any():
        stamped.append(COMBINED_SCREEN)

    def _stamp(frame: pd.DataFrame) -> pd.DataFrame:
        if frame.empty or not needed <= set(frame.columns):
            return frame
        probe = frame[[*keys, "part"]].astype(str)
        values = probe.merge(screens, on=[*keys, "part"], how="left")
        frame = frame.copy()
        for column in stamped:
            frame[column] = values[column].to_numpy()
        return frame

    return _stamp(words), _stamp(fixations)


def onestop_raw_frames(
    root: str | Path,
    *,
    regime: str = "ordinary",
    parts: Iterable[str] | None = None,
    variant: str = "public",
    download: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) OneStop ``(words, fixations)`` frames.

    Reads the interest-area + fixation reports for each chosen ``part`` of
    ``regime`` from ``root`` (fetching the public reports from OSF first when
    ``download=True``). The reports already match the bundled demo's schema, so
    the returned frames go through the same auto-detect → normalize path as an
    upload — no OneStop-specific column mapping is needed here.

    ``parts`` is any subset of the seven trial parts (default: Paragraph;
    :func:`onestop_regime_parts` lists every part of a regime). A public part
    other than Paragraph is cut to ``regime`` by its ``question_preview`` /
    ``repeated_reading_trial`` flags. Each part is a *screen* of its
    trial (``part`` → ``screen_id``, plus a ``screen_index`` in presentation
    order), so a reading's title, passage and question screens are one trial.
    ``variant`` is
    ``"public"`` (OSF release) or ``"lacclab"`` (a local lab-processed export;
    superset schema, no download).
    """
    if regime not in _ONESTOP_REGIMES:
        raise ValueError(
            f"regime must be one of {sorted(_ONESTOP_REGIMES)}, got {regime!r}"
        )
    if variant not in ONESTOP_VARIANTS:
        raise ValueError(
            f"variant must be one of {list(ONESTOP_VARIANTS)}, got {variant!r}"
        )
    part_list = _normalize_onestop_parts(parts)
    root = Path(root)
    if download and variant == "public":
        download_onestop(root, regime=regime, parts=part_list)

    reports = [(kind, part) for kind in ("ia", "fixations") for part in part_list]
    # "0 of N" first — one report here is a whole IA or fixation file,
    # so a report only after it would hide most of the load from a gated card.
    progress.report(0, len(reports), unit="reports")
    word_frames, fix_frames = [], []
    for index, (kind, part) in enumerate(reports, start=1):
        frame = _read_onestop_part(root, kind, regime, part, variant)
        (word_frames if kind == "ia" else fix_frames).append(frame)
        progress.report(index, len(reports), unit="reports")
    from .data import coerce_flag

    flags = {
        flag
        for part_frame in [*word_frames, *fix_frames]
        if "repeated_reading_trial" in part_frame
        for flag in coerce_flag(
            part_frame["repeated_reading_trial"].drop_duplicates()
        ).dropna()
    }

    def combine(frames: list[pd.DataFrame]) -> pd.DataFrame:
        return pd.concat(
            [compose_onestop_ids(frame, mixed=len(flags) > 1) for frame in frames],
            ignore_index=True,
            sort=False,
        )

    words = combine(word_frames)
    fixations = combine(fix_frames)
    if len(part_list) > 1:
        words, fixations = _onestop_drop_unmatched_screens(words, fixations)
    from ..shared.constants import ONESTOP_FONT_FAMILY, ONESTOP_FONT_PX
    from .data import with_onestop_title_weight, with_stimulus_font

    words = with_stimulus_font(words, ONESTOP_FONT_PX, ONESTOP_FONT_FAMILY)
    words = with_onestop_title_weight(words)
    return onestop_parts_as_screens(words, fixations)


def _onestop_drop_unmatched_screens(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Keep only the screens both reports have, loudly.

    Several parts make each part a screen, and the OSF release has screens in
    one report only: its *Answers* fixation report holds 31 fixations of
    ``l55_519``'s first reading of ``2_9_2_Ele`` that its interest-area report
    has no row for. They are left out, so every screen of the corpus has its
    words and its fixations, and `report_missing_screens` names them. A frame
    without the identity columns is returned untouched.
    """
    keys = ["participant_id", "unique_trial_id", "part"]
    if not (set(keys) <= set(words.columns) and set(keys) <= set(fixations.columns)):
        return words, fixations
    word_keys = pd.MultiIndex.from_frame(words[keys].astype(str))
    fix_keys = pd.MultiIndex.from_frame(fixations[keys].astype(str))
    shared = word_keys.unique().intersection(fix_keys.unique())
    keep_words = word_keys.isin(shared)
    keep_fix = fix_keys.isin(shared)
    omitted: list[tuple[str, ...]] = []
    for name, frame, keep in (
        ("word box", words, keep_words),
        ("fixation", fixations, keep_fix),
    ):
        if not keep.all():
            dropped = frame.loc[~keep, keys].drop_duplicates()
            missing = "Fixations" if name == "word box" else "Words"
            omitted.extend(
                (*row, missing)
                for row in dropped.astype(str).itertuples(index=False, name=None)
            )
            _LOGGER.warning(
                "OneStop: dropped %d %s row(s) on %d screen(s) the other report "
                "does not have (e.g. %s).",
                int((~keep).sum()),
                name,
                len(dropped),
                ", ".join(
                    "/".join(map(str, row)) for row in dropped.head(3).to_numpy()
                ),
            )
    # A fresh index: later steps align on it, and a gapped one is how a
    # positional assignment quietly lands on the wrong rows.
    kept = fixations.loc[keep_fix].reset_index(drop=True)
    report_missing_screens(kept, omitted)
    return words.loc[keep_words].reset_index(drop=True), kept


def load_onestop(
    root: str | Path,
    *,
    regime: str = "ordinary",
    parts: Iterable[str] | None = None,
    variant: str = "public",
    download: bool = False,
    names: str = "source",
) -> ScanpathData:
    """Load OneStop as normalized ``(words, fixations)`` frames, ready to plot.

    OneStop's presentation monitor was 2560×1440 px (``ONESTOP_MONITOR`` in this
    module, where the source is cited). Pass that as ``canvas_size`` to
    [`plot_scanpath`][scanpath_studio.api.plot_scanpath] for true-to-scale rendering.
    The reports already match the bundled demo's schema, so they load through the same
    auto-detection as any other data.

    Args:
        root: A folder holding the OneStop reports, or (public variant only) to download
            them into.
        regime: ``"ordinary"``, ``"information_seeking"``, ``"repeated"`` or
            ``"information_seeking_repeated"``.
        parts: Any subset of ``Title``, ``Question_Preview``, ``Paragraph``,
            ``Questions``, ``Answers``, ``QA`` and ``Feedback``. Left out,
            ``Paragraph``.
        variant: ``"public"`` for the OSF release, ``"lacclab"`` for the lab's local
            export.
        download: Fetch the chosen regime and parts into ``root`` on first use. The
            public reports are large.
        names: ``"source"`` for OneStop's own column names, ``"canonical"`` for the
            internal ones (see `api.load_scanpath_data`).

    Returns:
        A :class:`~scanpath_studio.api.ScanpathData`: the normalized
        ``(words, fixations)`` frames, with ``.column_names`` mapping the
        dataset's own column names.

    Examples:
        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_onestop(
            "data/OneStop", regime="ordinary", parts=["Paragraph"], download=True
        )
        pid, tid = sps.list_trials(words, fixations).iloc[0]  # one reading
        fig = sps.plot_scanpath(words, fixations, pid, tid, canvas_size=(2560, 1440))
        ```
    """
    words_raw, fixations_raw = onestop_raw_frames(
        root, regime=regime, parts=parts, variant=variant, download=download
    )

    return normalize_onestop(words_raw, fixations_raw, names=names)


def normalize_onestop(
    words_raw: pd.DataFrame, fixations_raw: pd.DataFrame, *, names: str
) -> ScanpathData:
    from .. import api

    return api.load_scanpath_data(words=words_raw, fixations=fixations_raw, names=names)


def _expected_files(regime: str, parts: list[str]) -> str:
    listing = "\n".join(
        f"├─ {onestop_report_path(Path('<dir>'), kind, regime, part).name}"
        for part in parts
        for kind in ("ia", "fixations")
    )
    return f"""\
**Expected files**: this dataset's OSF reports, two per screen, directly in
the folder or fetched by **Download**. Only the *Paragraph* reports are
published per reading regime. The other screens' reports are shared by the four
OneStop datasets, and the app reads only this dataset's part of them:
```
<dir>/
{listing}
```
"""


def _downloads(options: Mapping[str, Any]) -> bool:
    """The public reports are an OSF download; the lacclab variant is a local
    export the loader refuses to download."""
    return bool((options.get("variant") or "public") == "public")


#: What each regime's dataset says about itself.
_DESCRIPTIONS = {
    "ordinary": "native English speakers reading Guardian articles for "
    "comprehension, without seeing the question first.",
    "information_seeking": "native English speakers reading Guardian articles "
    "after seeing the question they will answer.",
    "repeated": "native English speakers reading a paragraph for the second "
    "time, without seeing the question first.",
    "information_seeking_repeated": "native English speakers reading a "
    "paragraph for the second time, after seeing the question.",
}

#: Each regime's figures, counted from the reports at the OSF version
#: this module pins, through this app's own load of every part. The corpus
#: publishes figures for the whole release only, so these are measured, not
#: quoted; the pin is what makes them stay true. Recount after a pipeline
#: change that moves trials, texts or screens.
_COUNTS: dict[str, dict[str, int]] = {
    "ordinary": {
        "Participants": 180,
        "Texts": 330,
        "Trials": 10078,
        "Screens": 42291,
        "Words": 1631395,
        "Fixations": 1667158,
    },
    "information_seeking": {
        "Participants": 180,
        "Texts": 330,
        "Trials": 10080,
        "Screens": 52379,
        "Words": 1733477,
        "Fixations": 1568057,
    },
    "repeated": {
        "Participants": 180,
        "Texts": 324,
        "Trials": 1944,
        "Screens": 8136,
        "Words": 311363,
        "Fixations": 226189,
    },
    "information_seeking_repeated": {
        "Participants": 180,
        "Texts": 324,
        "Trials": 1944,
        "Screens": 10079,
        "Words": 330519,
        "Fixations": 198015,
    },
}


def _dataset(regime: str) -> PublicDataset:
    label = ONESTOP_REGIME_LABELS[regime]
    parts = onestop_regime_parts(regime)
    return PublicDataset(
        choice=ONESTOP_REGIME_CHOICES[regime],
        short=f"OneStop · {label}",
        variant=regime,
        variant_label=label,
        options={"regime": regime, "parts": parts},
        link_token=ONESTOP_REGIME_SOURCE_TOKENS[regime],
        language="English (L1)",
        size=f"{label} · all screens, from the OSF release",
        description=f"OneStop Eye Movements, {label.lower()}: {_DESCRIPTIONS[regime]}",
        published_counts=_COUNTS[regime],
        published_counts_source=(
            "Counted from the OSF reports at the version this release pins, "
            "by this app's own load of every part of the regime."
        ),
        download_hint=f"{2 * len(parts)} OSF reports, hundreds of MB each",
    )


ONESTOP = PublicCorpus(
    key="onestop",
    short="OneStop",
    datasets=tuple(map(_dataset, ONESTOP_REGIME_CHOICES)),
    family=CorpusFamily(
        name="OneStop Eye Movements",
        variant_kind="reading regime",
        language="English (L1)",
        download_size=onestop_download_bytes(ONESTOP_REGIME_CHOICES),
        published_counts={"Participants": 360, "Texts": 330},
        published_counts_source=(
            "Participants from the OneStop paper (Berzak et al. 2025). Texts are "
            "the 330 each first-reading regime covers. Trials and fixations add "
            "up the four reading regimes' own counts."
        ),
    ),
    link="https://github.com/lacclab/OneStop-Eye-Movements",
    license="CC BY 4.0 (texts: CC BY-SA 4.0)",
    provides="Fixations, word boxes, per-word reading measures and "
    "linguistic annotations, for every screen of a trial. One dataset per "
    "reading regime: " + ", ".join(ONESTOP_REGIME_LABELS.values()) + ".",
    citation=CorpusCitation(
        key="berzak2025onestop",
        name="OneStop Eye Movements",
        authors=(
            ("Yevgeni", "Berzak"),
            ("Jonathan", "Malmaud"),
            ("Omer", "Shubi"),
            ("Yoav", "Meiri"),
            ("Ella", "Lion"),
            ("Roger P.", "Levy"),
        ),
        title=(
            "OneStop: A 360-participant English eye-tracking dataset with "
            "different reading regimes"
        ),
        year=2025,
        journal="Scientific Data",
        volume=12,
        number=1,
        pages="1995",
        doi="10.1038/s41597-025-06272-2",
    ),
    # The sample data is a subset of it, and the local export its lab version.
    also_from=frozenset({DEMO_CHOICE, ONESTOP_CHOICE}),
    multipart=True,
    screen=ONESTOP_MONITOR,
    folder=ONESTOP_PUBLIC_DEFAULT_DIR,
    folder_key="onestop_public",
    folder_help="The folder to download the OneStop reports into. They stay "
    "there, so only the first load downloads them. The four OneStop datasets "
    "can share it.",
    expected_files=_expected_files,
    cli_help="Load the OneStop corpus from DIR. The public variant downloads the "
    "reports for the chosen regime and parts from OSF on first use, tens "
    "to hundreds of MB each. The lacclab variant reads a local export. "
    "Choose with --onestop-regime, --onestop-part and --onestop-variant.",
    options=(
        LoaderOption(
            keyword="regime",
            flag="regime",
            choices=tuple(ONESTOP_REGIME_LABELS),
            default="ordinary",
            help="OneStop reading regime for --onestop (default: ordinary).",
        ),
        LoaderOption(
            keyword="variant",
            flag="variant",
            choices=ONESTOP_VARIANTS,
            default="public",
            help="OneStop source for --onestop: public, downloaded from OSF, or "
            "lacclab, a local lab-processed export with no download.",
        ),
        LoaderOption(
            keyword="parts",
            flag="part",
            choices=ONESTOP_PARTS,
            default=ONESTOP_DEFAULT_PARTS,
            repeatable=True,
            help="OneStop trial part for --onestop. Repeatable (default: "
            "Paragraph). With several, each part is a screen of its trial.",
        ),
    ),
    downloads=_downloads,
)
