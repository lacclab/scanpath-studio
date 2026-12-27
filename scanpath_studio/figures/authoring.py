"""Pure helpers for hand-authored scanpath documents and edits."""

from __future__ import annotations

import functools
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

import numpy as np
import pandas as pd

from ..shared.constants import HEBREW_SAMPLE_CHOICE, MANUAL_SAMPLE_CHOICE
from ..shared.documents import Document, DocumentFormat, decode, envelope, loads

AUTHORING_SCHEMA = 2
DEFAULT_DURATION_MS = 220
AUTHORED_ATTR = "scanpath_studio.authored"
DEFAULT_READING = {
    "participant_id": "author",
    "trial_id": "authored-1",
    "text_id": "authored-text",
}
SAMPLE_TEXT = "The cat sat\non the mat."
DEFAULT_LAYOUT = {
    "canvas_width": 1200,
    "margin": 70,
    "character_width": 13,
    "word_height": 32,
    "line_height": 58,
    "right_to_left": 0,
}
EVENT_COLUMNS = [
    "fixation_id",
    "order_in_trial",
    "word_id",
    "x",
    "y",
    "duration_ms",
]


@dataclass(frozen=True)
class AuthoringDocument:
    """Portable source text, layout settings, and stable fixation events."""

    text: str
    events: pd.DataFrame
    layout: dict[str, int]
    schema: int = AUTHORING_SCHEMA


def layout_text(
    text: str,
    *,
    canvas_width: int = 1200,
    margin: int = 70,
    character_width: int = 13,
    word_height: int = 32,
    line_height: int = 58,
    right_to_left: bool = False,
) -> pd.DataFrame:
    """Lay text into deterministic boxes while preserving explicit line breaks.

    Source lines are handled independently. Long lines wrap at ``canvas_width``;
    explicit blank lines still consume a line, so ``line_idx`` mirrors the text a
    user typed instead of collapsing all whitespace into one paragraph.
    """
    rows: list[dict[str, Any]] = []
    x, y, line = margin, margin, 0
    word_index = 1
    source_lines = str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for source_index, source_line in enumerate(source_lines):
        if source_index:
            x, y, line = margin, y + line_height, line + 1
        for token in re.findall(r"\S+", source_line):
            width = max(character_width * len(token), character_width * 2)
            if x > margin and x + width > canvas_width - margin:
                x, y, line = margin, y + line_height, line + 1
            rows.append(
                {
                    **DEFAULT_READING,
                    "word_id": float(word_index),
                    "text": token,
                    "line_idx": float(line),
                    # Canonical word geometry is box top-left + width/height.
                    "x": float(canvas_width - x - width if right_to_left else x),
                    "y": float(y),
                    "width": float(width),
                    "height": float(word_height),
                }
            )
            word_index += 1
            x += width + character_width
    return pd.DataFrame(
        rows,
        columns=[
            "participant_id",
            "trial_id",
            "text_id",
            "word_id",
            "text",
            "line_idx",
            "x",
            "y",
            "width",
            "height",
        ],
    )


def canvas_size(words: pd.DataFrame, layout: Mapping[str, int]) -> tuple[int, int]:
    height = 480
    if not words.empty:
        height = max(
            height, int((words["y"] + words["height"]).max() + layout["margin"])
        )
    return int(layout["canvas_width"]), height


def draft_filename(name: str) -> str:
    """A portable filename shared by the download and its reproduction code."""
    stem = re.sub(r"[^\w-]+", "-", name, flags=re.UNICODE).strip("-_")
    return f"{stem or 'scanpath'}.json"


def is_authored(*frames: pd.DataFrame | None) -> bool:
    return any(frame is not None and frame.attrs.get(AUTHORED_ATTR) for frame in frames)


def layout_problems(
    words: pd.DataFrame, *, canvas_width: int, margin: int
) -> list[str]:
    """Describe geometry that cannot fit inside the configured horizontal bounds."""
    if words.empty:
        return []
    overflow = words[
        (words["x"] < margin) | (words["x"] + words["width"] > canvas_width - margin)
    ]
    if overflow.empty:
        return []
    ids = ", ".join(str(int(value)) for value in overflow["word_id"].head(8))
    suffix = f" (+{len(overflow) - 8} more)" if len(overflow) > 8 else ""
    return [f"Too wide for the canvas: word {ids}{suffix}."]


def default_events(words: pd.DataFrame) -> pd.DataFrame:
    """Return one stable, centered fixation per word as the authoring seed."""
    if words.empty:
        return pd.DataFrame({key: pd.Series(dtype="float64") for key in EVENT_COLUMNS})
    ids = pd.Series(range(1, len(words) + 1), dtype="int64")
    return pd.DataFrame(
        {
            "fixation_id": ids,
            "order_in_trial": ids,
            "word_id": words["word_id"].astype(int).reset_index(drop=True),
            "x": (words["x"] + words["width"] / 2).reset_index(drop=True),
            "y": (words["y"] + words["height"] / 2).reset_index(drop=True),
            "duration_ms": DEFAULT_DURATION_MS,
        },
        columns=EVENT_COLUMNS,
    )


def sample_draft(
    source: str = MANUAL_SAMPLE_CHOICE,
) -> tuple[str, dict[str, int], pd.DataFrame]:
    """A fresh editable draft for the selected bundled drawing."""
    if source == HEBREW_SAMPLE_CHOICE:
        text = "החתול ישב\nעל השטיח."
        layout = {**DEFAULT_LAYOUT, "right_to_left": 1, "canvas_width": 600}
        # Two lines, with a second landing near the end of the last word.
        landings = [
            (1, 500, 82),
            (2, 431, 89),
            (3, 518, 141),
            (4, 458, 147),
            (4, 428, 142),
        ]
        events = pd.DataFrame(
            [
                (i, i, word, x, y, DEFAULT_DURATION_MS)
                for i, (word, x, y) in enumerate(landings, 1)
            ],
            columns=EVENT_COLUMNS,
        )
        return text, layout, events
    if source != MANUAL_SAMPLE_CHOICE:
        raise ValueError(f"Unknown hand-drawn sample: {source}")
    return SAMPLE_TEXT, dict(DEFAULT_LAYOUT), default_events(layout_text(SAMPLE_TEXT))


@functools.cache
def example_readings() -> tuple[tuple[str, str], ...]:
    """The Example study's readings, as ``(participant_id, trial_id)`` in the
    study's order: the ones `example_reading_draft` draws. The package ships
    the study, so it is read once."""
    from ..dataio.example_study import read_table

    words = read_table("words")
    pairs = words[["participant_id", "trial_id"]].drop_duplicates()
    return tuple((str(p), str(t)) for p, t in pairs.itertuples(index=False))


def example_reading_draft(
    participant_id: str, trial_id: str
) -> tuple[str, dict[str, int], pd.DataFrame]:
    """One Example study reading's passage as an editable drawing.

    The text keeps the study's own lines, on its screen's width, in its letter
    width and line pitch. The drawing lays words out its own way — a box starts
    at a word's first letter, and a one-letter word is two letters wide, so a
    line can wrap where the study's did not — so each fixation moves with its
    word: by the distance between the word's first letter in the study and in
    the drawing, across and down. A fixation off every word moves with the
    nearest word, on its line if there is one, and keeps no target. Order and
    durations are the reader's.
    """
    from ..analysis.measures import word_box_bounds, word_box_contains
    from ..dataio.example_study import (
        CHAR_ADVANCE,
        LINE_PITCH,
        MARGIN,
        SCREEN_SIZE,
        read_table,
    )

    def passage(frame: pd.DataFrame) -> pd.DataFrame:
        return frame[
            (frame["participant_id"].astype(str) == participant_id)
            & (frame["trial_id"].astype(str) == trial_id)
            & (frame["screen_id"] == "passage")
        ]

    words = passage(read_table("words")).sort_values("word_id")
    if words.empty:
        raise ValueError(
            f"The Example study has no reading {trial_id!r} by {participant_id!r}."
        )
    right_to_left = bool(words["right_to_left"].iloc[0])
    text = "\n".join(
        " ".join(line["text"].astype(str))
        for _, line in words.groupby("line_idx", sort=True)
    )
    # The drawing's one margin is both its left and its top: the study's
    # passage starts that far from both.
    layout = {
        "canvas_width": int(SCREEN_SIZE[0]),
        "margin": int(MARGIN),
        "character_width": int(CHAR_ADVANCE),
        "word_height": int(LINE_PITCH),
        "line_height": int(LINE_PITCH),
        "right_to_left": int(right_to_left),
    }
    drawn = layout_text(
        text,
        canvas_width=layout["canvas_width"],
        margin=layout["margin"],
        character_width=layout["character_width"],
        word_height=layout["word_height"],
        line_height=layout["line_height"],
        right_to_left=right_to_left,
    )
    # A word's first letter: in the study, half a space inside its box (a
    # centred tiling box, `measures.word_glyph_span`); in the drawing, at its
    # box's edge.
    x0, y0, x1, y1 = word_box_bounds(words)
    dx0, dy0, dx1, _dy1 = word_box_bounds(drawn)
    half = CHAR_ADVANCE / 2
    across = dx1 - (x1 - half) if right_to_left else dx0 - (x0 + half)
    down = dy0 - y0
    word_ids = words["word_id"].to_numpy(int)
    centres = (x0 + x1) / 2
    fixations = passage(read_table("fixations")).sort_values("timestamp_ms")
    xs = fixations["x"].to_numpy(float)
    ys = fixations["y"].to_numpy(float)
    inside = word_box_contains(xs[:, None], ys[:, None], (x0, y0, x1, y1))
    events = []
    durations = fixations["duration_ms"].to_numpy(int)
    for order, (x, y, duration, hits) in enumerate(
        zip(xs, ys, durations, inside, strict=True), 1
    ):
        hit = int(hits.argmax()) if hits.any() else None
        on_line = (y0 <= y) & (y < y1)
        distance = np.abs(centres - x) + np.where(on_line, 0.0, np.abs(y0 - y) * 1e3)
        nearest = hit if hit is not None else int(distance.argmin())
        events.append(
            (
                order,
                order,
                int(word_ids[hit]) if hit is not None else None,
                round(float(x + across[nearest]), 1),
                round(float(y + down[nearest]), 1),
                int(duration),
            )
        )
    return text, layout, pd.DataFrame(events, columns=EVENT_COLUMNS)


def _number(value: Any) -> float | None:  # noqa: ANN401 — float() needs a convertible type; it rejects the rest at run time
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _positive_int(value: object) -> int | None:
    number = _number(value)
    if number is None or number <= 0 or not float(number).is_integer():
        return None
    return int(number)


def _event_records(events: pd.DataFrame) -> list[dict[str, Any]]:
    """The rows of ``events`` as dicts keyed by column name."""
    return cast("list[dict[str, Any]]", events.to_dict("records"))


def event_target_word(event: Mapping[str, Any]) -> int | None:
    """Return an optional target word; spatial X/Y remain independently valid."""
    return _positive_int(event.get("word_id"))


def normalize_event_table(events: pd.DataFrame | None) -> pd.DataFrame:
    """Migrate/edit an event table into the stable schema-2 column contract."""
    frame = pd.DataFrame() if events is None else pd.DataFrame(events).copy()
    for column in EVENT_COLUMNS:
        if column not in frame:
            frame[column] = None
    frame = frame[EVENT_COLUMNS].reset_index(drop=True)
    if frame.empty:
        return default_events(pd.DataFrame())

    used_ids = [
        value for value in (_positive_int(v) for v in frame["fixation_id"]) if value
    ]
    next_id = max(used_ids, default=0) + 1
    used_orders = [
        value for value in (_positive_int(v) for v in frame["order_in_trial"]) if value
    ]
    next_order = max(used_orders, default=0) + 1
    for index in frame.index:
        if _positive_int(frame.at[index, "fixation_id"]) is None:
            frame.at[index, "fixation_id"] = next_id
            next_id += 1
        if _positive_int(frame.at[index, "order_in_trial"]) is None:
            frame.at[index, "order_in_trial"] = next_order
            next_order += 1
    return frame


def _is_scalar_cell(value: object) -> bool:
    return value is None or (
        isinstance(value, (str, int, float)) and not isinstance(value, bool)
    )


def event_records_frame(records: object) -> pd.DataFrame:
    """Build the normalized event table from untrusted JSON records.

    ``records`` comes from a link or a file, so its shape is checked before
    pandas sees it: a list of objects, each naming at least one event column,
    with numbers, numeric strings or blanks. Anything else raises ``ValueError``
    with a reason, rather than a ``TypeError`` from deep inside pandas.
    """
    if not isinstance(records, list):
        raise ValueError("Authored fixations must be a list of objects.")
    for number, record in enumerate(records, start=1):
        if not isinstance(record, dict):
            raise ValueError(f"Authored fixation {number} is not an object.")
        if not any(column in record for column in EVENT_COLUMNS):
            raise ValueError(
                f"Authored fixation {number} has none of the fields "
                f"{', '.join(EVENT_COLUMNS)}."
            )
        bad = sorted(
            str(key)
            for key in EVENT_COLUMNS
            if key in record and not _is_scalar_cell(record[key])
        )
        if bad:
            raise ValueError(
                f"Authored fixation {number} needs a number or a blank "
                f"in {', '.join(bad)}."
            )
    # IDs written as strings must also accept newly assigned integers when
    # another row omits its ID. The editor needs numeric columns throughout.
    frame = pd.DataFrame(records, columns=EVENT_COLUMNS)
    for key in EVENT_COLUMNS:
        try:
            frame[key] = pd.to_numeric(frame[key])
        except (ValueError, OverflowError) as exc:
            raise ValueError(
                f"Authored fixations need numbers or blanks in {key}."
            ) from exc
    frame, _ = reconcile_event_table(frame)
    return frame


def _structural_problems(frame: pd.DataFrame) -> list[str]:
    """Problems that make stable id/order reconciliation ambiguous."""
    problems: list[str] = []
    ids = [_positive_int(value) for value in frame["fixation_id"]]
    orders = [_positive_int(value) for value in frame["order_in_trial"]]
    duplicate_ids = sorted({value for value in ids if value and ids.count(value) > 1})
    duplicate_orders = sorted(
        {value for value in orders if value and orders.count(value) > 1}
    )
    if duplicate_ids:
        problems.append(
            "Fixation id must be unique; duplicate: "
            + ", ".join(str(value) for value in duplicate_ids)
            + "."
        )
    if duplicate_orders:
        problems.append(
            "Order must be unique; duplicate: "
            + ", ".join(str(value) for value in duplicate_orders)
            + "."
        )
    return problems


def event_problems(words: pd.DataFrame, events: pd.DataFrame | None) -> list[str]:
    """Report structural conflicts and rows with no usable position."""
    frame = normalize_event_table(events)
    problems = _structural_problems(frame)
    unusable = unusable_event_rows(words, frame)
    if unusable:
        listed = ", ".join(str(number) for number in unusable[:10])
        suffix = f" (+{len(unusable) - 10} more)" if len(unusable) > 10 else ""
        problems.append(
            f"No X/Y and no valid target word, so not drawn: row {listed}{suffix}."
        )
    return problems


def reconcile_event_table(
    events: pd.DataFrame | None, selected_fixation_id: int | None = None
) -> tuple[pd.DataFrame, int | None]:
    """Normalize table edits and preserve selection by stable fixation id."""
    frame = normalize_event_table(events)
    problems = _structural_problems(frame)
    if problems:
        raise ValueError(" ".join(problems))
    ids = {_positive_int(value) for value in frame["fixation_id"]}
    selected = selected_fixation_id if selected_fixation_id in ids else None
    return frame, selected


def _add_fixation(frame: pd.DataFrame, event: Mapping[str, Any]) -> int:
    """Append the fixation an ``add`` event places, in place; its new id."""
    x, y = _number(event.get("x")), _number(event.get("y"))
    if x is None or y is None:
        raise ValueError("A new fixation needs finite X and Y coordinates.")
    duration = _number(event.get("duration_ms", DEFAULT_DURATION_MS))
    if duration is None or duration <= 0:
        raise ValueError("A new fixation needs a positive duration.")
    existing_ids = [_positive_int(value) or 0 for value in frame["fixation_id"]]
    existing_orders = [_positive_int(value) or 0 for value in frame["order_in_trial"]]
    fixation_id = max(existing_ids, default=0) + 1
    frame.loc[len(frame)] = {
        "fixation_id": fixation_id,
        "order_in_trial": max(existing_orders, default=0) + 1,
        "word_id": event_target_word(event) or np.nan,
        "x": x,
        "y": y,
        "duration_ms": duration,
    }
    return fixation_id


def _edit_fixation(
    frame: pd.DataFrame,
    event: Mapping[str, Any],
    action: str,
    fixation_id: int | None,
) -> None:
    """Write a ``move`` or ``update`` event's fields onto its fixation, in
    place; a missing or unknown fixation id raises."""
    if fixation_id is None:
        raise ValueError("The canvas edit has no valid fixation id.")
    matches = frame.index[
        frame["fixation_id"].map(_positive_int).eq(fixation_id)
    ].tolist()
    if not matches:
        raise ValueError(f"Fixation {fixation_id} no longer exists.")
    allowed = (
        {"x", "y"}
        if action == "move"
        else {
            "x",
            "y",
            "word_id",
            "duration_ms",
            "order_in_trial",
        }
    )
    for field in allowed:
        if field in event:
            # Draft files can store numbers as strings. A numeric edit from
            # the canvas needs a column that also accepts a cleared target.
            if field in {"x", "y", "duration_ms", "word_id"}:
                frame[field] = pd.to_numeric(frame[field], errors="coerce").astype(
                    float
                )
            frame.at[matches[0], field] = event[field]


def apply_authoring_event(
    events: pd.DataFrame | None,
    event: Mapping[str, Any],
    *,
    selected_fixation_id: int | None = None,
) -> tuple[pd.DataFrame, int | None]:
    """Apply one compact canvas event keyed by stable ``fixation_id``."""
    frame, selected = reconcile_event_table(events, selected_fixation_id)
    action = str(event.get("type", ""))
    fixation_id = _positive_int(event.get("fixation_id"))
    if action == "add":
        selected = _add_fixation(frame, event)
    elif action in {"move", "update"}:
        _edit_fixation(frame, event, action, fixation_id)
        selected = fixation_id
    elif action == "delete":
        if fixation_id is not None:
            frame = frame[
                ~frame["fixation_id"].map(_positive_int).eq(fixation_id)
            ].reset_index(drop=True)
        selected = None if selected == fixation_id else selected
    elif action == "select":
        selected = fixation_id
    else:
        raise ValueError(f"Unknown authoring event: {action or '(blank)'}.")
    return reconcile_event_table(frame, selected)


def _word_key(text: object) -> str:
    """A word as a target names it: letters and digits, case folded — so a
    punctuation or capitalisation fix leaves the target where it was."""
    return "".join(char for char in str(text).casefold() if char.isalnum())


def _target_keys(words: pd.DataFrame) -> dict[int, str]:
    if words.empty:
        return {}
    return {
        int(word_id): _word_key(text)
        for word_id, text in zip(words["word_id"], words["text"], strict=True)
    }


def follow_target_words(
    old_words: pd.DataFrame,
    new_words: pd.DataFrame,
    events: pd.DataFrame,
    stale: Mapping[int, tuple[int, str]],
) -> pd.DataFrame:
    """Follow unique words through insertions. Leave ambiguous targets for review.

    Previously flagged rows still refer to an earlier draft. Never retarget
    them by looking up a different word that inherited the same position.
    """
    from collections import Counter

    before, after = _target_keys(old_words), _target_keys(new_words)
    old_counts, new_counts = Counter(before.values()), Counter(after.values())
    unique = {
        key: number
        for number, key in after.items()
        if key and old_counts[key] == new_counts[key] == 1
    }
    moves = {
        number: unique[key]
        for number, key in before.items()
        if key in unique and unique[key] != number
    }
    moved = events["word_id"].map(moves)
    changed = moved.notna() & ~events["fixation_id"].isin(stale)
    if not changed.any():
        return events
    result = events.copy()
    result.loc[changed, "word_id"] = moved[changed].astype(int)
    return result


def stale_target_words(
    old_words: pd.DataFrame, new_words: pd.DataFrame, events: pd.DataFrame | None
) -> dict[int, tuple[int, str]]:
    """The fixations whose target word a text edit removed or replaced, as
    ``{fixation_id: (word_id, the word it named)}``.

    Editing the stimulus keeps every authored fixation as it is — X/Y, order,
    duration and id. Only the optional target word can go out of date: its id
    may no longer exist, or now name a different word. Those are reported, not
    changed; a punctuation or capitalisation fix to the word is not a change.
    :func:`unresolved_targets` says which are still out of date later on.
    """
    if events is None or events.empty:
        return {}
    before, after = _target_keys(old_words), _target_keys(new_words)
    stale: dict[int, tuple[int, str]] = {}
    for event in _event_records(normalize_event_table(events)):
        word_id = event_target_word(event)
        fixation_id = _positive_int(event.get("fixation_id"))
        if word_id is None or fixation_id is None or word_id not in before:
            continue
        if after.get(word_id) != before[word_id]:
            stale[fixation_id] = (word_id, before[word_id])
    return stale


def unresolved_targets(
    stale: Mapping[int, tuple[int, str]], words: pd.DataFrame, events: pd.DataFrame
) -> dict[int, int]:
    """``{fixation_id: word_id}`` for the entries of :func:`stale_target_words`
    that are still out of date: the fixation exists, still targets that word id,
    and the text there is still not the word it named. Changing or clearing the
    target, deleting the fixation or undoing the text edit resolves one."""
    if not stale or events is None or events.empty:
        return {}
    current = _target_keys(words)
    targets = {
        _positive_int(event.get("fixation_id")): event_target_word(event)
        for event in _event_records(normalize_event_table(events))
    }
    return {
        fixation_id: word_id
        for fixation_id, (word_id, named) in stale.items()
        if targets.get(fixation_id) == word_id and current.get(word_id) != named
    }


def unusable_event_rows(words: pd.DataFrame, events: pd.DataFrame) -> list[int]:
    """Return rows that have neither usable X/Y nor a valid word fallback."""
    if events is None or events.empty:
        return []
    valid_words = (
        set(words["word_id"].astype(int))
        if not words.empty and "word_id" in words
        else set()
    )
    unusable: list[int] = []
    for number, event in enumerate(_event_records(events), start=1):
        has_xy = (
            _number(event.get("x")) is not None and _number(event.get("y")) is not None
        )
        if not has_xy and event_target_word(event) not in valid_words:
            unusable.append(number)
    return unusable


def authored_fixations(words: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """Normalize authored events into the ordinary canonical fixation schema."""
    columns = [
        "participant_id",
        "trial_id",
        "text_id",
        "x",
        "y",
        "duration_ms",
        "timestamp_ms",
        "fixation_id",
        "word_id",
        "order_in_trial",
        "path_source",
        "timing_source",
    ]
    if events is None or events.empty:
        return pd.DataFrame(columns=columns)
    frame, _ = reconcile_event_table(events)
    centers = pd.DataFrame(columns=["x", "y"])
    if not words.empty:
        centers = words.set_index(words["word_id"].astype(int))[
            ["x", "y", "width", "height"]
        ].copy()
        centers["x"] = centers["x"] + centers["width"] / 2
        centers["y"] = centers["y"] + centers["height"] / 2

    frame = frame.assign(
        _order=frame["order_in_trial"].map(_positive_int),
        _row=range(len(frame)),
    ).sort_values(["_order", "_row"], kind="stable")
    rows: list[dict[str, Any]] = []
    timestamp = 0.0
    for event in _event_records(frame):
        word_id = event_target_word(event)
        x, y = _number(event.get("x")), _number(event.get("y"))
        if (
            (x is None or y is None)
            and word_id is not None
            and word_id in centers.index
        ):
            if x is None:
                x = float(cast("float", centers.loc[word_id, "x"]))
            if y is None:
                y = float(cast("float", centers.loc[word_id, "y"]))
        if x is None or y is None:
            continue
        duration = _number(event.get("duration_ms"))
        timing_source = (
            "authored" if duration is not None and duration > 0 else "default"
        )
        duration = (
            duration
            if duration is not None and duration > 0
            else float(DEFAULT_DURATION_MS)
        )
        order = _positive_int(event.get("order_in_trial"))
        fixation_id = _positive_int(event.get("fixation_id"))
        # reconcile_event_table numbered every event that lacked either.
        assert order is not None and fixation_id is not None
        rows.append(
            {
                **DEFAULT_READING,
                "path_source": "authored",
                "timing_source": timing_source,
                "x": x,
                "y": y,
                "duration_ms": duration,
                "timestamp_ms": timestamp,
                "fixation_id": float(fixation_id),
                "word_id": float(word_id)
                if word_id is not None and word_id in centers.index
                else float("nan"),
                "order_in_trial": int(order),
            }
        )
        timestamp += duration
    fixations = pd.DataFrame(rows, columns=columns)
    fixations.attrs[AUTHORED_ATTR] = True
    return fixations


def _json_records(events: pd.DataFrame) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in normalize_event_table(events).to_dict("records"):
        records.append(
            {
                str(key): None
                if value is None or (isinstance(value, float) and math.isnan(value))
                else value
                for key, value in row.items()
            }
        )
    return records


def authoring_json(
    text: str,
    events: pd.DataFrame,
    *,
    layout: Mapping[str, int] | None = None,
) -> str:
    """Serialize a schema-2 source document for portable save/restore."""
    body = drawing_body(text, events, layout=layout)
    return json.dumps(envelope(AUTHORING_FILE, body), indent=2)


def drawing_body(
    text: str, events: pd.DataFrame, *, layout: Mapping[str, int] | None
) -> Document:
    """One editable drawing, shared by single-trial and dataset drafts."""
    layout_value = {**DEFAULT_LAYOUT, **dict(layout or {})}
    if not layout_value.get("right_to_left"):
        layout_value.pop("right_to_left", None)
    return {"text": text, "layout": layout_value, "fixations": _json_records(events)}


#: What the user is told about a file that is not a draft. A draft from a newer
#: version is refused with `decode`'s own message, which says so.
_NOT_AUTHORING = "That file isn't a draft file saved from this screen."
#: Schema 2 added the layout; a schema-1 draft is laid out by default.
AUTHORING_FILE = DocumentFormat(
    name="draft file",
    version=AUTHORING_SCHEMA,
    not_this=_NOT_AUTHORING,
    migrations=(lambda draft: {**draft, "layout": {}},),
)


def parse_authoring_document(payload: str) -> AuthoringDocument:
    """Restore one drawing from a single-trial draft file."""
    return parse_drawing_body(read_draft(payload, AUTHORING_FILE))


def read_draft(payload: str, fmt: DocumentFormat) -> Document:
    """Read a bounded JSON document and migrate it to the caller's format."""
    try:
        value = loads(payload)
    except (ValueError, RecursionError):
        raise ValueError(_NOT_AUTHORING) from None
    return decode(fmt, value)


def parse_drawing_body(value: Mapping[str, object]) -> AuthoringDocument:
    """Validate one drawing, including its layout and fixation table."""
    text = value.get("text")
    if not isinstance(text, str):
        raise ValueError(_NOT_AUTHORING)
    events = value.get("fixations", [])
    if not isinstance(events, list):
        raise ValueError("The draft file's fixations must be a list.")
    frame = event_records_frame(events)
    layout = value.get("layout", {})
    if not isinstance(layout, dict):
        raise ValueError("The draft file's layout must be an object.")
    unknown = sorted(set(layout) - set(DEFAULT_LAYOUT))
    if unknown:
        raise ValueError(f"Unknown authoring layout option: {', '.join(unknown)}.")
    try:
        normalized_layout = {
            key: int({**DEFAULT_LAYOUT, **layout}[key]) for key in DEFAULT_LAYOUT
        }
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Authoring layout values must be whole numbers.") from exc
    return AuthoringDocument(text, frame, normalized_layout)
