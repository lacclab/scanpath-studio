"""What the Data page says about a loaded dataset: the Statistics counts and
spreads, the screen catalogue, and the Participants, Trials and Texts tables
built from the recordings when no table of their own is attached.

Streamlit-free: `tabs` wraps the costly ones in ``st.cache_data`` and draws
them.
"""

from __future__ import annotations

import itertools
from collections import Counter
from collections.abc import Callable, Hashable, Iterable
from typing import Any, NamedTuple

import numpy as np
import pandas as pd
from pandas.api.typing import DataFrameGroupBy

from ..figures.export import strip_local_paths
from ..shared.constants import WORD_KEY
from . import metadata
from .data import (
    participant_placeholders,
    separate_screens,
    shareable_frame,
    text_ids,
    trial_keys,
    trial_part_catalog,
)
from .multipart import (
    PART_KEY,
    SCREEN_ID,
    SCREEN_INDEX,
    combined_rows,
    counted_once,
    screens_in_order,
)
from .readings import safe_summary


class Recordings(NamedTuple):
    """A dataset's recording tables, as the Data page summarises them."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame | None = None

    def counted_once(self) -> Recordings:
        """The tables without their combined screens (`multipart.counted_once`)."""
        gaze = None if self.raw_gaze is None else counted_once(self.raw_gaze)
        return Recordings(counted_once(self.words), counted_once(self.fixations), gaze)


def part_catalog_for_display(
    words: pd.DataFrame, fixations: pd.DataFrame, raw_gaze: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Use MultiplEYE's fixation-onset order if cached word order is stale."""
    try:
        return trial_part_catalog(words, fixations, raw_gaze)
    except ValueError as exc:
        if (
            str(exc) == "Multipart metadata 'screen_index' conflicts across tables."
            and "screen_kind" in fixations.columns
        ):
            return trial_part_catalog(fixations, raw_gaze)
        raise


def screen_catalog_status(
    words: pd.DataFrame, fixations: pd.DataFrame, raw_gaze: pd.DataFrame | None
) -> tuple[pd.DataFrame, str]:
    """The screen catalogue and ``""``, or an empty one and why it can't be built."""
    try:
        return part_catalog_for_display(words, fixations, raw_gaze), ""
    except ValueError as exc:
        return pd.DataFrame(), f"{exc} Check the screen mappings in Edit dataset."


# The Texts and Stimuli tables' column naming the screens readers saw
# differently.
STIMULUS_VERSIONS_COLUMN = "Differs by reader"


def _entity_counts(frames: list[pd.DataFrame], keys: list[str]) -> pd.DataFrame:
    """The distinct ``keys`` across ``frames`` — every frame that carries them."""
    parts = [
        f[keys].dropna().drop_duplicates()
        for f in frames
        if not f.empty and all(k in f.columns for k in keys)
    ]
    if not parts:
        return pd.DataFrame(columns=keys)
    return pd.concat(parts, ignore_index=True).drop_duplicates(ignore_index=True)


def _count_by(
    out: pd.DataFrame,
    frame: pd.DataFrame,
    keys: list[str],
    label: str,
) -> pd.DataFrame:
    """Left-join ``frame``'s row count per ``keys`` onto ``out`` as ``label``;
    0 where ``frame`` has none."""
    if frame.empty or not all(k in frame.columns for k in keys):
        return out
    counts = frame.groupby(keys, dropna=True).size().rename(label).reset_index()
    out = out.merge(counts, on=keys, how="left")
    out[label] = out[label].fillna(0).astype(int)
    return out


def _constant_columns(
    grouped: DataFrameGroupBy[Any, Any], candidates: list[str]
) -> list[str]:
    """The ``candidates`` that hold at most one value in every group."""
    constant = []
    for column in candidates:
        try:
            if grouped[column].nunique(dropna=True).max() <= 1:
                constant.append(column)
        except TypeError:
            # Nested values in an extra Parquet column have no scalar group count.
            continue
    return constant


def _with_constants(
    out: pd.DataFrame, frames: list[pd.DataFrame], keys: list[str]
) -> pd.DataFrame:
    """Add every column that holds one value per ``keys`` row to ``out``.

    Per trial: conditions, answers, list or batch ids arrive repeated on each
    fixation (or AOI) row of their trial. Per reader: age, group, session or
    list arrive the same way. One value per row of ``out`` is what makes them
    facts about it. Fixations are read first, then the AOI rows for any column
    they do not carry. A column with the same value in every row says nothing
    about any one of them and is left out, as is one that repeats a column
    already shown (``unique_paragraph_id`` beside the text id). Local paths
    are cut to their file name.
    """
    shown = {tuple(out[c].astype("string").fillna("").tolist()) for c in out.columns}
    for frame in frames:
        if frame.empty or not all(k in frame.columns for k in keys):
            continue
        frame = shareable_frame(frame)
        candidates = [c for c in frame.columns if c not in out.columns]
        if not candidates:
            continue
        grouped = frame.groupby(keys, dropna=True, sort=False)
        constant = _constant_columns(grouped, candidates)
        if not constant:
            continue
        values = strip_local_paths(grouped[constant].first().reset_index())
        values = out[keys].merge(values, on=keys, how="left")
        for column in constant:
            col = values[column]
            if col.nunique(dropna=True) <= 1:
                continue
            signature = tuple(col.astype("string").fillna("").tolist())
            if signature in shown:
                continue
            shown.add(signature)
            out[column] = col.to_numpy()
    return out


_PID, _TID, _XID = "participant_id", "trial_id", "text_id"


def _participant_ids(tables: Recordings, reading_texts: pd.DataFrame) -> pd.DataFrame:
    words, fixations, raw_gaze = tables
    recordings = [fixations, words]
    frames = [*recordings, raw_gaze] if raw_gaze is not None else recordings
    pid, tid, xid = _PID, _TID, _XID
    out = _entity_counts(frames, [pid])
    if out.empty:
        return out
    trials = _entity_counts(frames, [pid, tid])
    out = _count_by(out, trials, [pid], "# Trials")
    texts = reading_texts[[pid, xid]].drop_duplicates()
    out = _count_by(out, texts, [pid], "# Texts")
    out = _count_by(out, fixations, [pid], "# Fixations")
    if raw_gaze is not None:
        out = _count_by(out, raw_gaze, [pid], "# Gaze samples")
    out = _with_constants(out, recordings, [pid])
    return out.sort_values(pid, ignore_index=True).rename(
        columns={pid: "Participant ID"}
    )


def _trial_ids(tables: Recordings, reading_texts: pd.DataFrame) -> pd.DataFrame:
    words, fixations, raw_gaze = tables
    recordings = [fixations, words]
    frames = [*recordings, raw_gaze] if raw_gaze is not None else recordings
    pid, tid, xid = _PID, _TID, _XID
    out = _entity_counts(frames, [pid, tid])
    if out.empty:
        return out
    texts = reading_texts
    if not texts.empty:
        texts = (
            texts.astype({xid: "string"})
            .groupby([pid, tid])[xid]
            .agg(lambda s: ", ".join(sorted(s.unique())))
            .reset_index()
        )
        out = out.merge(texts, on=[pid, tid], how="left")
    out = _count_by(out, fixations, [pid, tid], "# Fixations")
    if "word_id" in words.columns:
        out = _count_by(out, words, [pid, tid], "# Words")
    if raw_gaze is not None:
        out = _count_by(out, raw_gaze, [pid, tid], "# Gaze samples")
    out = _with_constants(out, recordings, [pid, tid])
    return out.sort_values([pid, tid], ignore_index=True).rename(
        columns={pid: "Participant ID", tid: "Trial ID", xid: "Text ID"}
    )


def _text_ids(
    reading_texts: pd.DataFrame, passages: Callable[[pd.DataFrame], pd.DataFrame]
) -> pd.DataFrame:
    pid, xid = _PID, _XID
    # A text can have recorded gaze or fixations without a Words table.
    out = reading_texts[[xid]].drop_duplicates().rename(columns={xid: "Text ID"})
    if out.empty:
        return out
    texts_table = passages(reading_texts)
    if not texts_table.empty:
        out = out.merge(texts_table, on="Text ID", how="left")
    readers = (
        reading_texts[[xid, pid]].drop_duplicates().rename(columns={xid: "Text ID"})
    )
    out = _count_by(out, readers, ["Text ID"], "# Participants")
    if "# Participants" in out.columns:
        first = ["Text ID", "# Participants"]
        out = out[first + [c for c in out.columns if c not in first]]
    return out


def ids_from_data(
    kind: str,
    tables: Recordings,
    reading_texts: pd.DataFrame,
    passages: Callable[[pd.DataFrame], pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """The participants / trials / texts the loaded data names, with counts.

    What the Participants/Trials/Texts tabs show when no separate table is
    attached: the ids are in the fixation and AOI rows either way, so an empty
    tab read as "this dataset has none". Counts only — distinct ids and row
    counts, nothing computed from the eye movements — and, on the trial rows,
    the data's own columns that hold one value per trial or per reader
    (:func:`_with_constants`).

    ``kind`` is ``"participant"``, ``"trial"`` or ``"text"``. ``reading_texts``
    is each reading's text (`metadata.recording_keys` of ``tables``), and
    ``passages`` builds the Texts table's passages from it
    (:func:`stimuli_table` on the words when not given). A combined screen's
    rows are on the separate screens too, so they are not counted.
    """
    tables = tables.counted_once()
    reading_texts = reading_texts.dropna(subset=[_XID])
    if kind == "participant":
        return _participant_ids(tables, reading_texts)
    if kind == "trial":
        return _trial_ids(tables, reading_texts)
    if passages is None:

        def passages(texts: pd.DataFrame) -> pd.DataFrame:
            return stimuli_table(tables.words, reading_texts=texts)

    return _text_ids(reading_texts, passages)


#: The word-table columns a passage is built from, where the table has them.
_PASSAGE_COLUMNS = (
    "text_id",
    "unique_text_id",
    SCREEN_ID,
    SCREEN_INDEX,
    "screen_kind",
    "word_id",
    WORD_KEY,
    "line_idx",
    "x",
    "y",
    "text",
)


def text_feature_columns(words: pd.DataFrame) -> dict[str, str]:
    """The Texts table's mean columns and the word feature each averages:
    every numeric linguistic feature ``words`` brings or the app computes
    from it (`aggregation.available_features`), such as word length."""
    from ..analysis.aggregation import available_features

    return {
        f"Mean {_lower_first(label)}": column
        for label, (column, categorical) in available_features(words).items()
        if not categorical
    }


#: The number of words' key among the text characteristics; every other key is
#: the word feature a mean averages.
N_WORDS = "n_words"


def characteristic_columns(words: pd.DataFrame) -> dict[str, str]:
    """The text characteristics ``words`` give, by key, with the column
    `text_characteristics` holds each in: the number of words, then the mean
    of each numeric word feature (:func:`text_feature_columns`)."""
    means = {column: label for label, column in text_feature_columns(words).items()}
    return {N_WORDS: "# Words", **means}


def characteristic_label(column: str) -> str:
    """How a chart names a `characteristic_columns` column."""
    return "Number of words" if column == "# Words" else column


def text_characteristics(
    words: pd.DataFrame, *, screen: str | None = None
) -> pd.DataFrame:
    """One row per text in ``words``: its number of words and the mean of each
    word feature over them, as :func:`stimuli_table` counts and averages them,
    without the text itself. ``screen`` keeps one screen of each text.

    A text is what the reading measures beside it are grouped by
    (`data.text_column`). Rows without a mapped text ID, whose ``text_id`` is
    their trial's, name no text and are left out."""
    from .data import TEXT_ID_COLUMNS, TEXT_ID_MAPPED, text_column

    columns = characteristic_columns(words).values()
    field = text_column(words)
    if field is None:
        return pd.DataFrame(columns=["Text ID", *columns])
    if TEXT_ID_MAPPED in words:
        words = words.loc[words[TEXT_ID_MAPPED].fillna(False).astype(bool)]
    others = words.columns.intersection([c for c in TEXT_ID_COLUMNS if c != field])
    words = words.drop(columns=others).rename(columns={field: "text_id"})
    table = stimuli_table(words, screen=screen)
    return table[["Text ID", *(c for c in columns if c in table.columns)]]


def _lower_first(label: str) -> str:
    """``label`` as the middle of a sentence: a leading acronym such as
    GPT-2 keeps its capitals."""
    first = label.split(" ", 1)[0]
    return label if first[:2].isupper() else label[:1].lower() + label[1:]


def text_screens(words: pd.DataFrame) -> list[str]:
    """The screens the texts' words are on, in reading order
    (`multipart.screens_in_order`); none for a dataset without screens."""
    if SCREEN_ID not in words.columns:
        return []
    screens = words[SCREEN_ID].dropna().astype(str)
    if SCREEN_INDEX not in words.columns:
        return list(dict.fromkeys(screens))
    return screens_in_order(screens, words.loc[screens.index, SCREEN_INDEX])


def stimuli_table(
    words: pd.DataFrame,
    *,
    reading_texts: pd.DataFrame | None = None,
    screen: str | None = None,
) -> pd.DataFrame:
    """One row per Text ID, with the stimulus text reconstructed from its words.

    The word table carries one row per word per text (and, for per-participant
    tables, repeated once per reader). We collapse identical word rows across
    participants, then join each text's words in reading order (line, then word
    id) into a single passage string. With ``reading_texts`` (each reading's
    text, as the Participants and Trials tables count them), a reading's words
    belong to the text it recorded where that is unambiguous, else to the
    words' ``unique_text_id``, then their ``text_id``.

    A multipart text is read screen by screen, and its word ids (and lines)
    may start again on every screen: a word is ``(screen, word id)`` there, the
    screens go in their ``screen_index`` order (the earliest any reader saw
    each, since MultiplEYE shuffles question screens per reader), and every
    screen of a text with more than one opens with its own ``[screen id]``
    marker — naming the screen's kind when the data has one — with a
    *# Screens* column beside.

    A word whose id is blank is a word of its own, never merged with another
    blank one (:func:`aggregation.mark_word_positions`); such words follow the numbered words
    of their line, in the order of their place on the screen.

    Readers need not all have seen the same words (:func:`_reader_versions`):
    a screen — or a single-screen text — that two readers saw differently is
    shown once per version, the most-seen first, each marked ``seen by`` its
    readers, and the *Differs by reader* column names those screens. *# Words*
    counts the text as most of its readers saw it, and each *Mean …* column
    (:func:`text_feature_columns`) averages a word feature over those words,
    leaving out words without a value.

    ``screen`` keeps one screen of each text, such as its passage without
    the question after it: *# Words*, the means and the text are that
    screen's, and a text without it has no row. A screen none of the words
    are on is refused. A combined screen (`multipart.COMBINED_SCREEN`) shows
    words of the separate screens again, so it is read only as ``screen``.
    """
    empty = pd.DataFrame(columns=["Text ID", "# Words", "Text"])
    if words.empty or "text_id" not in words.columns or "text" not in words.columns:
        return empty
    words = counted_once(words) if screen is None else _one_screen(words, screen)
    if words.empty:
        return empty
    means = text_feature_columns(words)
    words = _with_features(words, means.values())

    multipart = SCREEN_ID in words.columns
    reading = [c for c in ("participant_id", "trial_id") if c in words.columns]
    sub = _passage_words(words, reading, reading_texts, extra=list(means.values()))
    if sub.empty:
        return empty
    if multipart:
        _add_screen_order(sub)

    # Collapse identical word rows coming from multiple participants (stimulus
    # AoIs are shared by every reader; per-participant tables repeat them). On
    # a multipart text a word is only the same word on the same screen, and of
    # the same version of it.
    word_key = ["text_id", *([SCREEN_ID] if multipart else [])]
    sub = _distinct_words(sub, word_key, reading)

    screen_sort = ["_screen_order", "_screen_last", SCREEN_ID] if multipart else []
    sort_cols = (
        ["text_id"]
        + screen_sort
        + ["_version"]
        + [c for c in ("line_idx", "word_id", "_blank_rank") if c in sub.columns]
    )
    sub = sub.sort_values(sort_cols, kind="stable", na_position="last")

    # Only surface unique_text_id as its own column when it actually differs
    # from text_id (after the unique_paragraph_id fallback they're identical).
    has_unique = "unique_text_id" in sub.columns and not (
        sub["unique_text_id"].astype(str).eq(sub["text_id"].astype(str)).all()
    )
    parts = _passage_parts(sub, word_key, multipart=multipart)
    unique_ids = (
        sub.groupby("text_id", sort=False)["unique_text_id"].agg(
            lambda ids: ", ".join(ids.dropna().astype(str).unique())
        )
        if has_unique
        else None
    )

    rows = []
    # `sub` is sorted by text first, so each text's parts are consecutive.
    records = parts.to_dict("records")
    for text_id, text_parts in itertools.groupby(records, key=lambda p: p["text_id"]):
        row = _passage_row(text_id, list(text_parts), multipart=multipart)
        if unique_ids is not None:
            row["Unique Text ID"] = unique_ids[text_id]
        rows.append(row)

    result = pd.DataFrame(rows)
    if means:
        result = result.merge(
            _feature_means(sub, means), on="Text ID", how="left", validate="1:1"
        )
    ordered = [
        "Text ID",
        *(["Unique Text ID"] if has_unique else []),
        *(["# Screens"] if multipart and screen is None else []),
        "# Words",
        *means,
        *(
            [STIMULUS_VERSIONS_COLUMN]
            if result[STIMULUS_VERSIONS_COLUMN].ne("").any()
            else []
        ),
        "Text",
    ]
    return result[[c for c in ordered if c in result.columns]]


def _one_screen(words: pd.DataFrame, screen: str | None) -> pd.DataFrame:
    """``words`` on ``screen`` only; all of them when ``screen`` is None."""
    if screen is None:
        return words
    if SCREEN_ID not in words.columns:
        raise ValueError("screen= picks a screen, but the words have no screens.")
    if screen not in (screens := text_screens(words)):
        raise ValueError(
            f"No screen {screen!r} in the words; their screens are "
            + ", ".join(screens)
            + "."
        )
    return words[words[SCREEN_ID].astype("string").eq(screen).fillna(False)]


def _with_features(words: pd.DataFrame, columns: Iterable[str]) -> pd.DataFrame:
    """``words`` with each feature column, computed where the app computes it
    (`aggregation.with_feature`)."""
    from ..analysis.aggregation import with_feature

    for column in columns:
        words = with_feature(words, column)
    return words


def _feature_means(sub: pd.DataFrame, means: dict[str, str]) -> pd.DataFrame:
    """Each text's mean of every feature in ``means``, over its words as most
    of its readers saw them (each unit's version 0) — the words *# Words*
    counts."""
    shown = sub[sub["_version"].eq(0) & sub["_word"].notna()]
    values = pd.DataFrame(
        {
            # A log frequency of an unseen word can be infinite: no value.
            label: pd.to_numeric(shown[column], errors="coerce").replace(
                [np.inf, -np.inf], np.nan
            )
            for label, column in means.items()
        },
        index=shown.index,
    )
    return (
        values.groupby(shown["text_id"], sort=False)
        .mean()
        .rename_axis("Text ID")
        .reset_index()
    )


def _passage_words(
    words: pd.DataFrame,
    reading: list[str],
    reading_texts: pd.DataFrame | None,
    *,
    extra: list[str] | None = None,
) -> pd.DataFrame:
    """The word rows a passage is built from, each under the text it belongs
    to, with the ``extra`` columns beside; rows of no text are dropped."""
    cols = [c for c in _PASSAGE_COLUMNS if c in words.columns]
    cols += [c for c in extra or () if c in words.columns and c not in cols]
    if reading_texts is None:
        sub = words[[*reading, *cols]].copy()
    else:
        # A text table uses the same identity as its participant and trial counts.
        # A default copied from the trial ID may be superseded by another table.
        identity = ["participant_id", "trial_id"]
        recorded = metadata.unambiguous_readings(reading_texts).rename(
            columns={"text_id": "_recorded_text"}
        )
        sub = (
            words[[*identity, *cols]]
            .astype(dict.fromkeys(identity, "str"))
            .merge(recorded, on=identity, how="left", validate="many_to_one")
        )
        own = sub.get("unique_text_id", sub["text_id"]).fillna(sub["text_id"])
        sub["text_id"] = sub.pop("_recorded_text").fillna(own)
    return sub.dropna(subset=["text_id"])


def _add_screen_order(sub: pd.DataFrame) -> None:
    """Give every row of a multipart text its screen's place in the text, as
    ``_screen_order`` and ``_screen_last`` columns added to ``sub``: the earliest
    and the latest any reader had it, as `multipart.screens_in_order` sorts them."""
    sub[SCREEN_ID] = sub[SCREEN_ID].astype("string").fillna("")
    position = (
        pd.to_numeric(sub[SCREEN_INDEX], errors="coerce")
        if SCREEN_INDEX in sub.columns
        else pd.Series(np.nan, index=sub.index)
    )
    screens = position.groupby([sub["text_id"], sub[SCREEN_ID]], dropna=False)
    sub["_screen_order"] = screens.transform("min")
    sub["_screen_last"] = screens.transform("max")


def _distinct_words(
    sub: pd.DataFrame, word_key: list[str], reading: list[str]
) -> pd.DataFrame:
    """Each word of each version of a ``word_key`` unit once, with the word as
    the passage shows it (``_word``), its version (``_version``) and who saw
    that version (``_seen_by``, blank when every reader saw the same words).
    Adds its working columns to ``sub`` itself before taking the distinct rows."""
    from ..analysis.aggregation import mark_word_positions, word_position_columns

    mark_word_positions(sub, [*word_key, *reading])
    seen_by = None
    if "word_id" in sub.columns and reading:
        sub["_version"], seen_by = _reader_versions(sub, word_key, reading)
    else:
        sub["_version"] = 0
    if "word_id" in sub.columns:
        # Of a word id listed twice, keep the first that shows a word — the one
        # its version was told apart by. Words without an id are told apart by
        # their rank, so each stays a word of its own.
        shown_first = np.argsort(sub["_word"].isna().to_numpy(), kind="stable")
        sub = sub.iloc[shown_first].drop_duplicates(
            subset=[*word_key, "_version", *word_position_columns(sub)]
        )
    else:
        # A word's place and spelling tell it apart; a value carried beside
        # it, such as a feature that differs by reader, does not.
        sub = sub.drop_duplicates(
            subset=[
                c
                for c in sub.columns
                if c in _PASSAGE_COLUMNS
                and c not in (SCREEN_INDEX, "x", "y", *reading)
                or c.startswith("_")
            ]
        )
    if seen_by is not None and not seen_by.empty:
        sub = sub.merge(seen_by, on=[*word_key, "_version"], how="left")
        sub["_seen_by"] = sub["_seen_by"].fillna("")
    else:
        sub["_seen_by"] = ""
    return sub


def _passage_parts(
    sub: pd.DataFrame, word_key: list[str], *, multipart: bool
) -> pd.DataFrame:
    """One part per version of each screen (of each text, without screens), in
    reading order, its words joined in one pass over the whole table."""
    part_key = [*word_key, "_version"]
    kept = sub.dropna(subset=["_word"])
    # The sort keeps each part's words consecutive: split them where it changes.
    part_id = kept.groupby(part_key, sort=False).ngroup().to_numpy()
    starts = np.flatnonzero(np.diff(part_id, prepend=-1))
    chunks = (
        np.split(kept["_word"].to_numpy(dtype=object), starts[1:])
        if starts.size
        else []
    )
    joined = kept.iloc[starts][part_key].assign(
        _n_words=np.array([len(chunk) for chunk in chunks], dtype=int),
        _words=np.array([" ".join(chunk) for chunk in chunks], dtype=object),
    )
    parts = (
        sub.drop_duplicates(part_key)[[*part_key, "_seen_by"]]
        .merge(joined, on=part_key, how="left")
        .fillna({"_n_words": 0, "_words": ""})
    )
    if multipart and "screen_kind" in sub.columns:
        kinds = sub.groupby(word_key, sort=False)["screen_kind"].agg(
            ["nunique", "first"]
        )
        kinds = kinds["first"].where(kinds["nunique"] == 1).rename("_kind")
        parts = parts.merge(kinds.reset_index(), on=word_key, how="left")
    return parts


def _screen_marker(part: dict[Hashable, Any], *, multipart: bool) -> str:
    labels = []
    if multipart:
        label = part[SCREEN_ID] or "(no screen id)"
        kind = part.get("_kind")
        if pd.notna(kind) and str(kind).lower() not in label.lower():
            label = f"{label} · {kind}"
        labels.append(label)
    if part["_seen_by"]:
        labels.append(f"seen by {part['_seen_by']}")
    return f"[{' · '.join(labels)}]"


def _passage_row(
    text_id: object, text_parts: list[dict[Hashable, Any]], *, multipart: bool
) -> dict[str, Any]:
    """The Texts table's row for one text, from its parts in reading order."""
    screens: dict[str | None, list[dict[Any, Any]]] = {}
    for part in text_parts:
        screens.setdefault(part[SCREEN_ID] if multipart else None, []).append(part)
    pieces, differing = [], []
    for screen, versions in screens.items():
        if len(versions) > 1:
            count = f"{len(versions)} versions"
            if len({part["_words"] for part in versions}) < len(versions):
                count += "; some differ only in word ids"
            where = None if screen is None else screen or "(no screen id)"
            differing.append(count if where is None else f"{where} ({count})")
        for part in versions:
            marked = len(screens) > 1 or bool(part["_seen_by"])
            marker = _screen_marker(part, multipart=multipart) if marked else ""
            pieces.append(" ".join(p for p in (marker, part["_words"]) if p))
    row = {
        "Text ID": text_id,
        # The text as most of its readers saw it: each screen's version 0.
        "# Words": sum(int(v[0]["_n_words"]) for v in screens.values()),
        STIMULUS_VERSIONS_COLUMN: ", ".join(differing),
        "Text": " ".join(pieces),
    }
    if multipart:
        row["# Screens"] = len(screens)
    return row


def _reader_versions(
    sub: pd.DataFrame, unit: list[str], reading: list[str]
) -> tuple[np.ndarray, pd.DataFrame]:
    """Each word row's version of its ``unit`` (a text, or one screen of it).

    A reading's version is the set of its ``(word id, word)`` pairs — a word
    without an id paired with its rank among those (``_blank_rank``) — taking
    the words the passage shows (``_word``: no blank cells, the first word of an
    id listed twice): readings that saw the same words under the same ids share
    one, while an answer order drawn per reader, or feedback on the reader's own
    answer, makes another. Returns the version's rank within its unit for every
    row of ``sub`` — 0 for the one the most participants saw, then by the first
    reader's name — and, for each unit with more than one version, who saw each:
    one row per ``unit`` and ``_version``, with ``_seen_by`` naming the
    participants, or the trial where a reading has no participant id (a
    words-only table's placeholder is blank). A participant who read the unit
    more than once and saw more than one version is named with the trial of each.
    """
    from ..analysis.aggregation import word_set_keys

    reading_id = (
        sub.groupby([*unit, *reading], sort=False, dropna=False).ngroup().to_numpy()
    )

    # One row per reading from here on; ngroup numbers them 0, 1, ….
    first = np.flatnonzero(~pd.Series(reading_id).duplicated().to_numpy())
    readings = sub.iloc[first][unit].reset_index(drop=True)
    readings["_reading"] = reading_id[first]
    readings["_signature"] = word_set_keys(sub, reading_id)
    n_versions = readings.groupby(unit, dropna=False)["_signature"].transform("nunique")
    differs = (n_versions > 1).to_numpy()
    version = np.zeros(len(first), dtype=int)
    if not differs.any():
        return version[reading_id], pd.DataFrame(
            columns=[*unit, "_version", "_seen_by"]
        )
    readings = readings[differs].reset_index(drop=True)
    picked = first[differs]

    def _names(column: str) -> pd.Series:
        names = sub[column].iloc[picked].astype("string").reset_index(drop=True)
        return names.mask(names.str.strip().eq("").fillna(True))

    participant = _names(reading[0])
    trial = _names(reading[-1]).fillna("(no id)")
    readings["_person"] = participant.fillna(trial)
    readings["_reader"] = readings["_person"]
    if len(reading) > 1:
        again = (
            readings.groupby([*unit, "_person"], dropna=False)["_signature"]
            .transform("nunique")
            .gt(1)
            & participant.notna()
        )
        readings.loc[again, "_reader"] = (participant + " (" + trial + ")")[again]
    seen = (
        readings[[*unit, "_signature", "_reader", "_person"]]
        .drop_duplicates()
        .sort_values("_reader", kind="stable")
        .groupby([*unit, "_signature"], sort=False, dropna=False)
        .agg(
            _seen_by=("_reader", ", ".join),
            _first=("_reader", "first"),
            _n=("_person", "nunique"),
        )
        .reset_index()
        .sort_values(
            ["_n", "_first", "_seen_by"], ascending=[False, True, True], kind="stable"
        )
    )
    seen["_version"] = seen.groupby(unit, dropna=False).cumcount()
    readings = readings.merge(seen, on=[*unit, "_signature"])
    version[readings["_reading"].to_numpy()] = readings["_version"].to_numpy()
    return version[reading_id], seen[[*unit, "_version", "_seen_by"]]


def dataset_statistics(
    words: pd.DataFrame, fixations: pd.DataFrame, raw_gaze: pd.DataFrame
) -> dict[str, Any]:
    """Compute counts and averages for the same filtered set of readings.

    A combined screen's rows are on the separate screens too, so they are left
    out; ``n_combined_screens`` says how many such screens there are."""
    every = (words, fixations, raw_gaze)
    words, fixations, raw_gaze = (separate_screens(frame) for frame in every)
    left_out: set[tuple[object, ...]] = set()
    for whole, kept in zip(every, (words, fixations, raw_gaze), strict=True):
        if len(kept) < len(whole):
            parts = whole.loc[combined_rows(whole), list(PART_KEY)].drop_duplicates()
            left_out.update(parts.itertuples(index=False, name=None))
    n_combined = len(left_out)
    frames = {"fixations": fixations, "words": words, "raw_gaze": raw_gaze}
    keys = {table: trial_keys(frame) for table, frame in frames.items()}
    trials = set.union(*keys.values())
    # A dataset that names no participants has only the loader's placeholder
    # reader: its participant count is unknown (None), and trials per
    # participant would describe no actual reader.
    placeholders = participant_placeholders(*frames.values())
    per_reader = pd.Series(
        Counter(pid for pid, _ in trials if pid not in placeholders),
        dtype=int,
    )
    spread = []
    if not per_reader.empty:
        spread.append({"Metric": "Trials per participant", **safe_summary(per_reader)})
    for table, label in (
        ("fixations", "Fixations per trial"),
        ("words", "Words per trial"),
        ("raw_gaze", "Gaze samples per trial"),
    ):
        if not keys[table] or (table == "raw_gaze" and keys["fixations"]):
            continue
        # Average among trials with this table. The coverage column shows that denominator.
        counts = frames[table].groupby(["participant_id", "trial_id"]).size()
        spread.append({"Metric": label, **safe_summary(counts)})
    parts, screen_error = screen_catalog_status(words, fixations, raw_gaze)
    return {
        "parts": parts,
        "screen_error": screen_error,
        "n_combined_screens": n_combined,
        "n_participants": None if trials and per_reader.empty else len(per_reader),
        "n_trials": len(trials),
        "n_texts": len(text_ids(words, fixations, raw_gaze)),
        "recordings": {k: (len(frame), len(keys[k])) for k, frame in frames.items()},
        "fixations_without_words": len(keys["fixations"] - keys["words"]),
        "stats_df": pd.DataFrame(spread).rename(
            columns={"mean": "Mean", "std": "Std", "min": "Min", "max": "Max"}
        ),
    }
