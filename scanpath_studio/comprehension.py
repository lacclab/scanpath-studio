"""Read the structured comprehension questions in a stimulus table."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import cast


@dataclass(frozen=True)
class Question:
    """One structured comprehension question, every field already text."""

    number: str
    condition: str
    question: str
    target: str
    distractors: tuple[str, ...]


def _question_text(value: object) -> str | None:
    """A question field as text: ``""`` when absent, ``None`` when it is not a
    scalar (a list or an object where text belongs)."""
    if value is None:
        return ""
    if isinstance(value, float) and not math.isfinite(value):
        return ""
    if isinstance(value, (str, int, float, bool)):
        return str(value).strip()
    return None


def parse_comprehension_questions(raw: str) -> tuple[list[Question], int]:
    """``comprehension_questions`` JSON → ``(questions, records skipped)``.

    The column is data, so its shape is checked rather than assumed (a JSON
    *object* would iterate as its keys and crash every rerun of the trial).
    The root must be a list; each record an object whose fields are
    scalars and whose ``distractors`` is a list of scalars. A record that is
    not is skipped and counted; a value that is not JSON at all counts as one.
    """
    try:
        items = json.loads(raw)
    except (ValueError, TypeError):
        return [], 1
    if items in (None, "", [], {}):
        return [], 0
    if not isinstance(items, list):
        return [], 1
    questions: list[Question] = []
    skipped = 0
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            skipped += 1
            continue
        fields = {
            key: _question_text(item.get(key))
            for key in ("question_no", "condition", "question", "target")
        }
        distractors = item.get("distractors")
        if distractors is None:
            distractors = []
        texts = (
            [_question_text(d) for d in distractors]
            if isinstance(distractors, list)
            else [None]
        )
        if any(v is None for v in (*fields.values(), *texts)):
            skipped += 1
            continue
        fields = cast("dict[str, str]", fields)
        condition = fields["condition"]
        questions.append(
            Question(
                number=fields["question_no"] or str(i),
                condition="" if condition.lower() == "nan" else condition,
                question=fields["question"],
                target=fields["target"],
                distractors=tuple(t for t in texts if t),
            )
        )
    return questions, skipped
