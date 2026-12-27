"""A drawing dataset. Each trial owns its passage, layout and fixation clock."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any, cast

import pandas as pd

from ..shared.documents import Document, envelope
from .authoring import (
    AUTHORED_ATTR,
    AUTHORING_FILE,
    DEFAULT_LAYOUT,
    DEFAULT_READING,
    authored_fixations,
    authoring_json,
    canvas_size,
    drawing_body,
    layout_text,
    parse_drawing_body,
    read_draft,
)


@dataclass(frozen=True)
class AuthoredTrial:
    """An editable reading. Fixation and word IDs are local to this reading."""

    text: str
    layout: dict[str, int]
    events: pd.DataFrame
    trial_id: str = DEFAULT_READING["trial_id"]
    participant_id: str = DEFAULT_READING["participant_id"]
    text_id: str = DEFAULT_READING["text_id"]
    trial_name: str = ""
    condition: str = ""

    def words(self) -> pd.DataFrame:
        """Lay out this reading before assigning its dataset identifiers."""
        return layout_text(self.text, **cast("dict[str, Any]", self.layout))


_IDS = tuple(DEFAULT_READING)
_DETAILS = ("trial_name", "condition")
_FIELDS = (*_IDS, *_DETAILS)


def _single_trial(drawing: Document) -> Document:
    """Single-trial files used the same three identifiers for every drawing."""
    return {"trials": [{**drawing, **DEFAULT_READING}]}


# The newer envelope keeps a single-trial reader from losing other readings.
TRIALS_FILE = replace(
    AUTHORING_FILE,
    version=3,
    migrations=(*AUTHORING_FILE.migrations, _single_trial),
)


def _validate(trials: Sequence[AuthoredTrial]) -> None:
    if not trials:
        raise ValueError("A drawing needs at least one trial.")
    keys: set[tuple[str, str]] = set()
    passages: dict[str, str] = {}
    for number, trial in enumerate(trials, 1):
        for key in _FIELDS:
            value = getattr(trial, key)
            if not isinstance(value, str) or (key in _IDS and not value.strip()):
                expected = "a nonempty ID" if key in _IDS else "text"
                raise ValueError(f"Trial {number} needs {expected} in {key}.")
        pair = trial.participant_id, trial.trial_id
        if pair in keys:
            raise ValueError(
                f"Trial ID {trial.trial_id!r} occurs twice for participant "
                f"{trial.participant_id!r}."
            )
        keys.add(pair)
        if passages.setdefault(trial.text_id, trial.text) != trial.text:
            raise ValueError(f"Text ID {trial.text_id!r} names two different passages.")


def simple(trials: Sequence[AuthoredTrial]) -> bool:
    """Whether a single drawing can carry the entire draft unchanged."""
    return len(trials) == 1 and all(
        getattr(trials[0], key) == getattr(AuthoredTrial, key) for key in _FIELDS
    )


def trials_json(trials: Sequence[AuthoredTrial]) -> str:
    """Write all readings, keeping the single-drawing format when it suffices."""
    _validate(trials)
    if simple(trials):
        first = trials[0]
        return authoring_json(first.text, first.events, layout=first.layout)
    rows = [
        {
            **{key: getattr(trial, key) for key in _FIELDS},
            **drawing_body(trial.text, trial.events, layout=trial.layout),
        }
        for trial in trials
    ]
    return json.dumps(envelope(TRIALS_FILE, {"trials": rows}), indent=2)


def parse_trials(payload: str) -> list[AuthoredTrial]:
    """Read an entire draft or fail before replacing any drawing in the editor."""
    rows = read_draft(payload, TRIALS_FILE).get("trials")
    if not isinstance(rows, list):
        raise ValueError("The draft file's trials must be a list.")
    trials = []
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"Trial {number} must be an object.")
        try:
            drawing = parse_drawing_body(row)
        except (ValueError, OverflowError) as exc:
            raise ValueError(f"Trial {number} could not be loaded. {exc}") from exc
        trials.append(
            AuthoredTrial(
                drawing.text,
                drawing.layout,
                drawing.events,
                **{key: row.get(key, "") for key in _FIELDS},
            )
        )
    _validate(trials)
    return trials


def _stack(parts: list[pd.DataFrame]) -> pd.DataFrame:
    """Keep the canonical columns even in a dataset of blank canvases."""
    populated = [part for part in parts if not part.empty]
    result = pd.concat(populated or parts[:1], ignore_index=True)
    result.attrs[AUTHORED_ATTR] = True
    return result


def trial_frames(trials: Sequence[AuthoredTrial]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Resolve targets and timestamps within each trial before joining tables."""
    _validate(trials)
    words, fixations = [], []
    details = [key for key in _DETAILS if any(getattr(t, key) for t in trials)]
    for trial in trials:
        boxes = trial.words()
        path = authored_fixations(boxes, trial.events)
        for frame in (boxes, path):
            for key in _IDS:
                frame[key] = getattr(trial, key)
            for key in details:
                frame[key] = getattr(trial, key) or None
        words.append(boxes)
        fixations.append(path)
    return _stack(words), _stack(fixations)


def trial_canvas(trials: Sequence[AuthoredTrial]) -> tuple[int, int]:
    """The shared screen fitting every reading without rescaling coordinates."""
    _validate(trials)
    sizes = [canvas_size(t.words(), {**DEFAULT_LAYOUT, **t.layout}) for t in trials]
    return max(w for w, _ in sizes), max(h for _, h in sizes)
