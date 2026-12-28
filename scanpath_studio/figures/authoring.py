"""Pure helpers for hand-authored scanpath documents and edits."""

from __future__ import annotations

import difflib
import functools
import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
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
#: The Sample data's screen a reading's drawing starts from (its ``part``).
SAMPLE_PASSAGE = "Paragraph"
SAMPLE_TEXT = "The cat sat\non the mat."
DEFAULT_LAYOUT = {
    "canvas_width": 1200,
    "margin": 70,
    "character_width": 13,
    "word_height": 32,
    "line_height": 58,
    "right_to_left": 0,
}
#: The layout setting that holds the word boxes placed by hand, as
#: ``{word_id: (x, y, width, height)}``, each in place of the one `layout_text`
#: gives the word. Left out when there are none.
WORD_BOXES = "word_boxes"
#: The narrowest and lowest a word's box can be made on the canvas, in pixels.
MIN_WORD_SIZE = 8
MIN_CANVAS_HEIGHT = 480
Box = tuple[float, float, float, float]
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
    layout: dict[str, Any]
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
    word_boxes: Mapping[int, Box] | None = None,
) -> pd.DataFrame:
    """Lay text into deterministic boxes while preserving explicit line breaks.

    Source lines are handled independently. Long lines wrap at ``canvas_width``;
    explicit blank lines still consume a line, so ``line_idx`` mirrors the text a
    user typed instead of collapsing all whitespace into one paragraph. A word in
    ``word_boxes`` has that ``(x, y, width, height)`` instead; it keeps its line,
    and the other words stay where they are.
    """
    rows: list[dict[str, Any]] = []
    # A draft file's IDs are JSON keys, so text.
    placed = {int(word): box for word, box in (word_boxes or {}).items()}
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
            own = (canvas_width - x - width if right_to_left else x, y)
            left, top, box_width, box_height = placed.get(
                word_index, (*own, width, word_height)
            )
            rows.append(
                {
                    **DEFAULT_READING,
                    "word_id": float(word_index),
                    "text": token,
                    "line_idx": float(line),
                    # Canonical word geometry is box top-left + width/height.
                    "x": float(left),
                    "y": float(top),
                    "width": float(box_width),
                    "height": float(box_height),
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


def canvas_size(words: pd.DataFrame, layout: Mapping[str, Any]) -> tuple[int, int]:
    height = MIN_CANVAS_HEIGHT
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
    words: pd.DataFrame,
    *,
    canvas_width: int,
    margin: int,
    word_boxes: Mapping[int, Box] | None = None,
) -> list[str]:
    """Describe geometry that cannot fit inside the configured horizontal bounds:
    the margins, or the canvas for a word placed by hand."""
    if words.empty:
        return []
    bound = words["word_id"].isin(list(word_boxes or {})).map({True: 0}).fillna(margin)
    overflow = words[
        (words["x"] < bound) | (words["x"] + words["width"] > canvas_width - bound)
    ]
    if overflow.empty:
        return []
    ids = ", ".join(str(int(value)) for value in overflow["word_id"].head(8))
    suffix = f" (+{len(overflow) - 8} more)" if len(overflow) > 8 else ""
    return [f"Too wide for the canvas: word {ids}{suffix}."]


def _word_centers(words: pd.DataFrame) -> pd.DataFrame:
    """The ``x``, ``y`` of the whole pixel nearest each word's center, by word ID.
    Halves go up, as in the canvas's ``centerOf``."""
    centers = {
        "x": np.floor(words["x"] + words["width"] / 2 + 0.5),
        "y": np.floor(words["y"] + words["height"] / 2 + 0.5),
    }
    return pd.DataFrame(centers).set_index(words["word_id"].astype(int))


def default_events(words: pd.DataFrame | None = None) -> pd.DataFrame:
    """Return one stable, centered fixation per word as the authoring seed, or
    an empty table without words."""
    if words is None or words.empty:
        return pd.DataFrame({key: pd.Series(dtype="float64") for key in EVENT_COLUMNS})
    ids = pd.Series(range(1, len(words) + 1), dtype="int64")
    centers = _word_centers(words).reset_index()
    return pd.DataFrame(
        {
            "fixation_id": ids,
            "order_in_trial": ids,
            "word_id": centers["word_id"],
            "x": centers["x"],
            "y": centers["y"],
            "duration_ms": DEFAULT_DURATION_MS,
        },
        columns=EVENT_COLUMNS,
    )


def sample_draft(
    source: str = MANUAL_SAMPLE_CHOICE,
) -> tuple[str, dict[str, Any], pd.DataFrame]:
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


def _sample_passages() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The Sample data's paragraph screens, words and fixations: the screens
    `sample_reading_draft` draws. Empty before the data is downloaded."""
    from ..dataio.data import load_sample_data

    words, fixations = load_sample_data()
    if words.empty:
        return words, fixations
    return (
        words[words["part"] == SAMPLE_PASSAGE],
        fixations[fixations["part"] == SAMPLE_PASSAGE],
    )


def sample_readings() -> tuple[tuple[str, str], ...]:
    """The Sample data's readings, as ``(participant_id, trial_id)`` in its
    order; none before it is downloaded."""
    from ..dataio.sample_store import sample_folder

    folder = sample_folder()
    return _readings_in(folder) if folder is not None else ()


@functools.lru_cache(maxsize=2)
def _readings_in(folder: Path) -> tuple[tuple[str, str], ...]:  # noqa: ARG001 — the cache key
    """`sample_readings` of the Sample data in ``folder``."""
    words, _ = _sample_passages()
    pairs = words[["participant_id", "unique_trial_id"]].drop_duplicates()
    return tuple((str(p), str(t)) for p, t in pairs.itertuples(index=False))


def letter_scale(character_width: float) -> float:
    """How much larger than the default drawing's letters these are, never less
    than 1: what the canvas scales its labels, markers and margin by."""
    return max(1.0, character_width / DEFAULT_LAYOUT["character_width"])


def _screen_boxes(words: pd.DataFrame) -> tuple[np.ndarray, ...]:
    """The words' interest areas on the screen, as `word_box_bounds` gives them,
    from the Sample data's own columns."""
    from ..analysis.measures import word_box_bounds

    left, top = words["IA_LEFT"], words["IA_TOP"]
    return word_box_bounds(
        pd.DataFrame(
            {
                "x": left,
                "y": top,
                "width": words["IA_RIGHT"] - left,
                "height": words["IA_BOTTOM"] - top,
            }
        )
    )


def _passage_layout(
    text: str, words: pd.DataFrame
) -> tuple[dict[str, Any], pd.DataFrame]:
    """The drawing's settings for a passage of the Sample data, and its words
    laid out with them: the screen's letter width and line pitch, on a canvas
    as wide as the longest line and a margin each side, so that no line wraps.
    """
    from ..analysis.measures import word_box_bounds

    left, top, right, bottom = _screen_boxes(words)
    letters = words["IA_LABEL"].astype(str).str.len().to_numpy() + 1
    letter = round(float(np.median((right - left) / letters)))
    tops = np.unique(top)
    pitch = float(np.median(np.diff(tops) if len(tops) > 1 else bottom - top))
    lay_out = functools.partial(
        layout_text,
        text,
        character_width=letter,
        word_height=round(pitch),
        line_height=round(pitch),
    )
    unwrapped = lay_out(canvas_width=10**9, margin=0)
    widest = float(word_box_bounds(unwrapped)[2].max())
    margin = round(DEFAULT_LAYOUT["margin"] * letter_scale(letter))
    width = math.ceil(widest) + 2 * margin
    layout = {
        "canvas_width": width,
        "margin": margin,
        "character_width": letter,
        "word_height": round(pitch),
        "line_height": round(pitch),
        "right_to_left": 0,
    }
    return layout, lay_out(canvas_width=width, margin=margin)


def sample_reading_draft(
    participant_id: str, trial_id: str
) -> tuple[str, dict[str, Any], pd.DataFrame]:
    """One Sample data reading's paragraph as an editable drawing.

    The text keeps the experiment's own lines, in its letter width and line
    pitch. The drawing lays words out its own way — one margin on every side, in
    place of the screen's empty space, a box that starts at a word's first letter, a
    one-letter word two letters wide — so each fixation moves with its word: by
    the distance between the word's first letter on the screen and in the
    drawing, across and down. A fixation off every word moves with the nearest
    word, on its line if there is one, and keeps no target. Order and durations
    are the reader's.

    ``trial_id`` can leave out the reader's ID it starts with, as the app's trial
    list does.
    """
    all_words, all_fixations = _sample_passages()

    def reading(frame: pd.DataFrame) -> pd.DataFrame:
        trials = (trial_id, f"{participant_id}_{trial_id}")
        return frame[
            (frame["participant_id"].astype(str) == participant_id)
            & frame["unique_trial_id"].astype(str).isin(trials)
        ]

    if all_words.empty or (words := reading(all_words)).empty:
        raise ValueError(
            f"The Sample data has no reading {trial_id!r} by {participant_id!r}."
        )
    words = words.sort_values("IA_ID")
    text = "\n".join(
        " ".join(line["IA_LABEL"].astype(str))
        for _, line in words.groupby("IA_TOP", sort=True)
    )
    layout, drawn = _passage_layout(text, words)
    fixations = reading(all_fixations).sort_values("CURRENT_FIX_INDEX")
    return text, layout, _moved_with_words(words, drawn, fixations, layout)


def _moved_with_words(
    words: pd.DataFrame,
    drawn: pd.DataFrame,
    fixations: pd.DataFrame,
    layout: Mapping[str, Any],
) -> pd.DataFrame:
    """The reader's fixations as events on the ``drawn`` words, each moved as
    far as the word it is on, or the nearest one."""
    from ..analysis.measures import word_box_contains

    x0, y0, x1, y1 = _screen_boxes(words)
    # A word's first letter is half a space inside its box on the screen, and
    # at its box's edge in the drawing.
    across = drawn["x"].to_numpy(float) - (x0 + layout["character_width"] / 2)
    down = drawn["y"].to_numpy(float) - y0
    word_ids = drawn["word_id"].to_numpy(int)
    centers = (x0 + x1) / 2
    xs = fixations["CURRENT_FIX_X"].to_numpy(float)
    ys = fixations["CURRENT_FIX_Y"].to_numpy(float)
    durations = fixations["CURRENT_FIX_DURATION"].to_numpy(int)
    inside = word_box_contains(xs[:, None], ys[:, None], (x0, y0, x1, y1))
    events = []
    for order, (x, y, duration, hits) in enumerate(
        zip(xs, ys, durations, inside, strict=True), 1
    ):
        on_line = (y0 <= y) & (y < y1)
        distance = np.abs(centers - x) + np.where(on_line, 0.0, np.abs(y0 - y) * 1e3)
        word = int(hits.argmax()) if hits.any() else int(distance.argmin())
        events.append(
            (
                order,
                order,
                int(word_ids[word]) if hits.any() else None,
                float(round(x + across[word])),
                float(round(y + down[word])),
                int(duration),
            )
        )
    return pd.DataFrame(events, columns=EVENT_COLUMNS)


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
    """Return an optional word; spatial X/Y remain independently valid."""
    return _positive_int(event.get("word_id"))


def normalize_event_table(events: pd.DataFrame | None) -> pd.DataFrame:
    """Migrate/edit an event table into the stable schema-2 column contract."""
    frame = pd.DataFrame() if events is None else pd.DataFrame(events).copy()
    for column in EVENT_COLUMNS:
        if column not in frame:
            frame[column] = None
    frame = frame[EVENT_COLUMNS].reset_index(drop=True)
    if frame.empty:
        return default_events()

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
    return reconcile_event_table(frame)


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
        problems.append(f"No position, so not drawn: row {listed}{suffix}.")
    return problems


def off_canvas_problems(events: pd.DataFrame, canvas: tuple[int, int]) -> list[str]:
    """Name the fixations outside the ``(width, height)`` canvas, which only the
    table can bring back."""
    x, y = (pd.to_numeric(events[axis], errors="coerce") for axis in ("x", "y"))
    outside = events[(x < 0) | (x > canvas[0]) | (y < 0) | (y > canvas[1])]
    if outside.empty:
        return []
    listed = ", ".join(str(int(n)) for n in outside["order_in_trial"].head(10))
    suffix = f" (+{len(outside) - 10} more)" if len(outside) > 10 else ""
    return [
        f"Outside the canvas: fixation {listed}{suffix}. "
        "Change its X or Y under **Fixations** to bring it back."
    ]


def reconcile_event_table(events: pd.DataFrame | None) -> pd.DataFrame:
    """Normalize an event table, refusing one whose IDs or order clash."""
    frame = normalize_event_table(events)
    problems = _structural_problems(frame)
    if problems:
        raise ValueError(" ".join(problems))
    return frame


def word_at(words: pd.DataFrame, x: float, y: float) -> int | None:
    """The ID of the word whose box holds the point, or ``None`` off every box."""
    if words.empty:
        return None
    inside = words[
        (words["x"] <= x)
        & (x < words["x"] + words["width"])
        & (words["y"] <= y)
        & (y < words["y"] + words["height"])
    ]
    return None if inside.empty else int(inside["word_id"].iloc[0])


def place_on_words(words: pd.DataFrame, events: pd.DataFrame) -> pd.DataFrame:
    """``events`` with each blank X or Y filled in from the center of the row's
    word, as `authored_fixations` draws it. A row without one stays blank."""
    frame = normalize_event_table(events)
    frame[["x", "y"]] = frame[["x", "y"]].apply(pd.to_numeric, errors="coerce")
    if words.empty or not frame[["x", "y"]].isna().any(axis=None):
        return frame
    centers = _word_centers(words)
    targets = pd.to_numeric(frame["word_id"], errors="coerce")
    for field in ("x", "y"):
        frame[field] = frame[field].fillna(targets.map(centers[field]))
    return frame


def _positive_int_field(event: Mapping[str, Any], field: str) -> int:
    value = _positive_int(event.get(field))
    if value is None:
        raise ValueError(f"The edit has no valid {field.replace('_', ' ')}.")
    return value


def _finite_field(event: Mapping[str, Any], field: str) -> float:
    value = _number(event.get(field))
    if value is None:
        raise ValueError(f"{field.capitalize()} needs to be a number.")
    return value


def _duration_field(event: Mapping[str, Any]) -> float:
    value = _number(event.get("duration_ms", DEFAULT_DURATION_MS))
    if value is None or value <= 0:
        raise ValueError("The duration needs to be above 0 ms.")
    return value


def _renumber(frame: pd.DataFrame) -> pd.DataFrame:
    """``frame`` with its rows in reading order, numbered from 1."""
    orders = frame["order_in_trial"].map(_positive_int)
    frame = frame.loc[orders.sort_values(kind="stable").index].reset_index(drop=True)
    frame["order_in_trial"] = range(1, len(frame) + 1)
    return frame


def _add_fixation(
    frame: pd.DataFrame, words: pd.DataFrame, event: Mapping[str, Any]
) -> pd.DataFrame:
    x, y = _finite_field(event, "x"), _finite_field(event, "y")
    ids = [_positive_int(value) or 0 for value in frame["fixation_id"]]
    orders = [_positive_int(value) or 0 for value in frame["order_in_trial"]]
    asked = _positive_int(event.get("fixation_id"))
    frame.loc[len(frame)] = {
        "fixation_id": asked if asked and asked not in ids else max(ids, default=0) + 1,
        "order_in_trial": max(orders, default=0) + 1,
        "word_id": word_at(words, x, y) or np.nan,
        "x": x,
        "y": y,
        "duration_ms": _duration_field(event),
    }
    return frame


def _reorder(frame: pd.DataFrame, row: int, order: int) -> pd.DataFrame:
    """Move the fixation at ``row`` to place ``order`` in the reading, and the
    ones between along by one."""
    orders = frame["order_in_trial"].map(_positive_int)
    rows = [i for i in orders.sort_values(kind="stable").index if i != row]
    rows.insert(order - 1, row)
    frame = frame.loc[rows].reset_index(drop=True)
    frame["order_in_trial"] = range(1, len(frame) + 1)
    return frame


def _update_fixation(
    frame: pd.DataFrame, words: pd.DataFrame, event: Mapping[str, Any]
) -> pd.DataFrame:
    fixation_id = _positive_int_field(event, "fixation_id")
    matches = frame.index[frame["fixation_id"].map(_positive_int).eq(fixation_id)]
    if matches.empty:
        raise ValueError(f"Fixation {fixation_id} no longer exists.")
    row = int(matches[0])
    # Draft files can store numbers as strings, and a word can be blank.
    for field in ("x", "y", "word_id", "duration_ms"):
        frame[field] = pd.to_numeric(frame[field], errors="coerce").astype(float)
    moved = [field for field in ("x", "y") if field in event]
    for field in moved:
        frame.at[row, field] = _finite_field(event, field)
    if "duration_ms" in event:
        frame.at[row, "duration_ms"] = _duration_field(event)
    if "word_id" in event:
        frame.at[row, "word_id"] = event_target_word(event) or np.nan
    elif moved:
        x, y = _number(frame.at[row, "x"]), _number(frame.at[row, "y"])
        if x is not None and y is not None:
            frame.at[row, "word_id"] = word_at(words, x, y) or np.nan
    if "order_in_trial" in event:
        frame = _reorder(frame, row, _positive_int_field(event, "order_in_trial"))
    return frame


def apply_authoring_event(
    events: pd.DataFrame | None,
    event: Mapping[str, Any],
    words: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Apply one edit of the fixations, keyed by the stable ``fixation_id``.

    ``add`` places a fixation at ``x``, ``y``, with the ``fixation_id`` it asks for
    if that is free; ``update`` writes the fields the
    event names; ``delete`` removes one. A fixation placed or moved belongs to the
    word of ``words`` under it, or to none; an ``update`` that names a
    ``word_id`` keeps that one instead. A new ``order_in_trial`` moves the
    fixation there and renumbers the others."""
    frame = reconcile_event_table(events)
    words = layout_text("") if words is None else words
    action = event.get("type")
    if action == "add":
        frame = _add_fixation(frame, words, event)
    elif action == "update":
        frame = _update_fixation(frame, words, event)
    elif action == "delete":
        fixation_id = _positive_int_field(event, "fixation_id")
        frame = _renumber(
            frame[~frame["fixation_id"].map(_positive_int).eq(fixation_id)]
        )
    else:
        raise ValueError(f"Unknown authoring event: {action or '(blank)'}.")
    return reconcile_event_table(frame)


def _follow_words(
    before: pd.DataFrame,
    after: pd.DataFrame,
    events: pd.DataFrame,
    numbers: Mapping[int, int],
) -> pd.DataFrame:
    """``events`` on the words as they are ``after`` an edit moved, renamed or
    removed some. No fixation moves. One that belonged to the word under it
    belongs to the word under it now. One assigned to another word by hand keeps
    that word under its new number in ``numbers``, or takes the one under it when
    the word is gone."""
    frame = normalize_event_table(events)
    known = set() if before.empty else set(before["word_id"].astype(int))
    words: list[float] = []
    for event in _event_records(frame):
        word = event_target_word(event)
        word = word if word in known else None
        x, y = _number(event.get("x")), _number(event.get("y"))
        placed = x is not None and y is not None
        under = word_at(before, x, y) if placed else None
        if word == under or (word is not None and word not in numbers):
            word = word_at(after, x, y) if placed else None
        elif word is not None:
            word = numbers[word]
        words.append(np.nan if word is None else word)
    frame["word_id"] = pd.Series(words, index=frame.index, dtype=float)
    return frame


def relayout(
    text: str,
    layout: Mapping[str, Any],
    new_text: str,
    new_layout: Mapping[str, Any],
    events: pd.DataFrame,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """The ``(layout, events)`` of a drawing whose text or layout was edited.

    Every fixation stays where it is (`_follow_words`). A word placed by
    hand keeps its box for as long as the text still has it."""
    before = layout_text(text, **layout)
    old_tokens, new_tokens = (re.findall(r"\S+", t) for t in (text, new_text))
    matcher = difflib.SequenceMatcher(
        None, *([_word_key(t) for t in ts] for ts in (old_tokens, new_tokens)), False
    )
    numbers = {
        block.a + step + 1: block.b + step + 1
        for block in matcher.get_matching_blocks()
        for step in range(block.size)
    }
    settings = {k: v for k, v in new_layout.items() if k != WORD_BOXES}
    moved = {
        numbers[word]: box
        for word, box in new_layout.get(WORD_BOXES, {}).items()
        if word in numbers
    }
    if moved:
        settings[WORD_BOXES] = moved
    after = layout_text(new_text, **settings)
    return settings, _follow_words(before, after, events, numbers)


def edit_drawing(
    text: str,
    layout: Mapping[str, Any],
    events: pd.DataFrame,
    event: Mapping[str, Any],
) -> tuple[dict[str, Any], pd.DataFrame]:
    """The ``(layout, events)`` of a drawing after one edit made on its canvas
    or in its tables: a fixation's (`apply_authoring_event`), ``clear``, which
    removes them all, ``one_per_word``, which puts one on each word instead,
    ``place_word``, which gives a word the box ``x``, ``y``, ``width``,
    ``height``, or ``reset_words``, which gives every word its own box back."""
    settings = dict(layout)
    words = layout_text(text, **settings)
    action = event.get("type")
    if action in {"clear", "one_per_word"}:
        return settings, default_events(words if action == "one_per_word" else None)
    if action not in {"place_word", "reset_words"}:
        return settings, apply_authoring_event(events, event, words)
    boxes = dict(settings.pop(WORD_BOXES, {}))
    if action == "reset_words":
        boxes = {}
    else:
        word_id = _positive_int_field(event, "word_id")
        if not words["word_id"].eq(word_id).any():
            raise ValueError(f"Word {word_id} no longer exists.")
        # Part of a box off the canvas could not be dragged back.
        sides = canvas_size(words, layout)
        size = [
            min(max(_finite_field(event, field), MIN_WORD_SIZE), side)
            for field, side in zip(("width", "height"), sides, strict=True)
        ]
        corner = [
            min(max(_finite_field(event, field), 0.0), side - length)
            for field, side, length in zip(("x", "y"), sides, size, strict=True)
        ]
        boxes[word_id] = (*corner, *size)
    if boxes:
        settings[WORD_BOXES] = boxes
    after = layout_text(text, **settings)
    same = {int(word): int(word) for word in words["word_id"]}
    return settings, _follow_words(words, after, events, same)


def _word_key(text: str) -> str:
    """A word as an edit recognizes it: letters and digits, case folded, so a
    punctuation or capitalisation fix leaves it the same word. A token with
    neither is itself."""
    return "".join(char for char in text.casefold() if char.isalnum()) or text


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
    frame = reconcile_event_table(events)
    centers = pd.DataFrame(columns=["x", "y"])
    if not words.empty:
        centers = _word_centers(words)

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
    layout: Mapping[str, Any] | None = None,
) -> str:
    """Serialize a schema-2 source document for portable save/restore."""
    body = drawing_body(text, events, layout=layout)
    return json.dumps(envelope(AUTHORING_FILE, body), indent=2)


def drawing_body(
    text: str, events: pd.DataFrame, *, layout: Mapping[str, Any] | None
) -> Document:
    """One editable drawing, shared by single-trial and dataset drafts."""
    layout_value = {**DEFAULT_LAYOUT, **dict(layout or {})}
    for optional in ("right_to_left", WORD_BOXES):
        if not layout_value.get(optional):
            layout_value.pop(optional, None)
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


def _word_boxes(value: object) -> dict[int, Box]:
    """The word boxes placed by hand in a draft or a link, whose JSON names each
    word by a string."""
    if value is None:
        return {}
    problem = "Word boxes need a word number and an X, Y, width and height each."
    if not isinstance(value, dict):
        raise ValueError(problem)
    boxes: dict[int, Box] = {}
    for key, box in value.items():
        word_id = _positive_int(key)
        numbers = [_number(v) for v in box] if isinstance(box, list) else []
        if word_id is None or len(numbers) != 4 or None in numbers:
            raise ValueError(problem)
        x, y, width, height = cast("list[float]", numbers)
        if width <= 0 or height <= 0:
            raise ValueError(problem)
        boxes[word_id] = (x, y, width, height)
    return boxes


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
    unknown = sorted(set(layout) - {*DEFAULT_LAYOUT, WORD_BOXES})
    if unknown:
        raise ValueError(f"Unknown authoring layout option: {', '.join(unknown)}.")
    try:
        normalized_layout: dict[str, Any] = {
            key: int({**DEFAULT_LAYOUT, **layout}[key]) for key in DEFAULT_LAYOUT
        }
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Authoring layout values must be whole numbers.") from exc
    if boxes := _word_boxes(layout.get(WORD_BOXES)):
        normalized_layout[WORD_BOXES] = boxes
    return AuthoringDocument(text, frame, normalized_layout)
