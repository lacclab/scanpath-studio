"""The *Example study*: generated readings by six fictional readers.

Nothing here was recorded. A seeded generator writes a small reading study —
six readers in two groups, four short texts (one in Hebrew, read right to
left), two task conditions, a passage screen and a question screen per trial —
so the app has a dataset that works offline, needs no third-party data and
shows what the app does: replays with raw gaze, Compare, Corpus Analysis by
group and condition, multi-screen trials, right-to-left text, the trial
filters, annotations.

The readers are English–Hebrew bilinguals. ``reader_group`` says how each one
learned English: ``L1`` readers grew up with it and learned Hebrew later,
``L2`` readers the other way round. Each reads three English texts and one
Hebrew text, once, in one of two conditions (``condition``: ``Reading`` for
comprehension, or ``Skimming``), balanced across readers and texts.

The scanpaths are reading-like rather than modelled from theory: a walk over
the words in reading order that skips short words, refixates long ones,
regresses now and then, makes a return sweep at each line end (often landing
short and correcting), with log-normal fixation durations. A reader reading in
their second language fixates longer, skips less and regresses more; skimming
does the opposite. Each trial's raw gaze is sampled at 500 Hz around its
fixations, with minimum-jerk saccades between them and a little noise. One
reading holds a blink (a gap whose samples have no position and no pupil
value) and one drifts down the screen as it goes, for the drift tools.

The Words table carries the reading measures the app's own
`measures.compute_per_word_measures` computes from these fixations, as an
interest-area report would, so Corpus Analysis has measures to show.

Every random draw comes from a generator seeded by the reading it is for, so
:func:`generate` returns the same tables on every run under one NumPy, and the
files under ``sample_data/example_study/`` are its output. NumPy does not
promise the same draws across its versions, so the tests check the shipped
files (their columns, their rows, and measures that are the app's own on their
fixations) rather than regenerate them. After changing the generator or the
measures, regenerate the files and check what changed::

    uv run python -m scanpath_studio.dataio.example_study
    git diff --stat scanpath_studio/sample_data/example_study

then update the counts its dataset card publishes
(`dataset_registry._BUILTIN_DATASET_ABOUT`, checked by
`tests/test_dataset_published_counts.py`) and the words
`tests/test_example_study.py` measures by hand.
"""

from __future__ import annotations

import argparse
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import pandas as pd

#: Where the generated files ship, inside the package.
EXAMPLE_DIR = Path(__file__).parents[1] / "sample_data" / "example_study"
#: The three tables, by file stem.
TABLES = ("words", "fixations", "raw_gaze")

#: The screen every trial was "shown" on, in px.
SCREEN_SIZE = (1920, 1080)
#: The typeface the words are laid out in: a monospace font, whose letters
#: advance 0.6 em, so the app's word labels fill the boxes exactly.
FONT_PX = 30
FONT_FAMILY = "monospace"
CHAR_ADVANCE = 18.0
#: Lines are double spaced; a word's box spans its whole line.
LINE_PITCH = 80.0
MARGIN = 240.0
PASSAGE_TOP = 240.0
QUESTION_TOP = 280.0
ANSWER_TOP = 440.0
ANSWER_PITCH = 100.0
ANSWER_INDENT = 60.0
#: Screen px per degree of visual angle, for the saccades' durations: a 53 cm
#: wide 1920 px screen seen from 70 cm.
PX_PER_DEGREE = 44.0
SAMPLE_INTERVAL_MS = 2
#: The time between the passage's last fixation and the question's first.
SCREEN_GAP_MS = 400

SEED = 20261213
#: The reading whose raw gaze holds a blink, after this passage fixation.
BLINK_READING = ("p01", "ferry")
BLINK_AFTER_FIXATION = 18
BLINK_MS = 110
#: The reading whose gaze drifts down the screen during the passage, and by
#: how many px at its end.
DRIFT_READING = ("p05", "maps")
DRIFT_PX = 34.0

PASSAGE, QUESTION = "passage", "question"
READING, SKIMMING = "Reading", "Skimming"


@dataclass(frozen=True)
class Text:
    """One text: its passage, then a question with four answers."""

    text_id: str
    title: str
    language: str
    passage: str
    question: str
    answers: tuple[str, str, str, str]
    #: The index of the right answer in ``answers``.
    correct: int = 0

    @property
    def right_to_left(self) -> bool:
        return self.language == "Hebrew"


@dataclass(frozen=True)
class Reader:
    participant_id: str
    #: ``L1``: English is their first language; ``L2``: their second.
    group: str


TEXTS = (
    Text(
        "ferry",
        "The night ferry",
        "English",
        "The last ferry leaves the harbour at eleven. Most passengers sleep on "
        "the long wooden benches, but a few stand at the rail and watch the "
        "lights of the town grow small. By midnight the sea is dark and calm, "
        "and only the slow beat of the engine can be heard.",
        "When does the last ferry leave the harbour?",
        ("At eleven", "At midnight", "At dawn", "At noon"),
    ),
    Text(
        "bees",
        "Bees on the roof",
        "English",
        "A small bakery in the old quarter keeps three beehives on its flat "
        "roof. The bees visit the parks and window boxes nearby, and in late "
        "summer the baker collects enough honey to sweeten a whole year of "
        "bread. Regular customers claim they can taste the lime trees.",
        "Where does the bakery keep its beehives?",
        ("On its roof", "In a park", "In the cellar", "Beside the river"),
    ),
    Text(
        "maps",
        "The borrowed maps",
        "English",
        "When the old surveyor retired, he gave his hand-drawn maps to the "
        "village library. Children now borrow them to find forgotten paths "
        "through the woods. One map marks a spring that nobody could locate, "
        "until a dry summer revealed a ring of stones beside the stream.",
        "Who drew the maps that the library lends?",
        ("A surveyor", "A librarian", "The children", "A farmer"),
    ),
    Text(
        "fisherman",
        "הדייג",
        "Hebrew",
        "בכל בוקר יוצא הדייג הזקן אל הים לפני הזריחה. הוא בודק את הרשתות, "
        "שותה קפה שחור ומחכה לרוח. רק השחפים מלווים אותו מעל המים. כשהשמש "
        "עולה, הסירה כבר רחוקה מהחוף, והעיר עדיין ישנה.",
        "מתי יוצא הדייג אל הים?",
        ("לפני הזריחה", "בצהריים", "בערב", "בחצות"),
    ),
)

READERS = (
    Reader("p01", "L1"),
    Reader("p02", "L1"),
    Reader("p03", "L1"),
    Reader("p04", "L2"),
    Reader("p05", "L2"),
    Reader("p06", "L2"),
)

#: Words a reader skips often and reads quickly whatever their length.
_FUNCTION_WORDS = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "to",
        "in",
        "on",
        "at",
        "and",
        "but",
        "by",
        "its",
        "it",
        "is",
        "he",
        "his",
        "they",
        "them",
        "can",
        "be",
        "only",
        "now",
        "that",
        "when",
        "one",
        "few",
    ]
)


# --- Layout -----------------------------------------------------------------


@dataclass(frozen=True)
class Box:
    """One word's interest area on a screen.

    Boxes tile their line: each holds its word and half a space either side,
    and spans the line's full pitch, as an EyeLink interest-area report's do.
    The word's letters run from ``start`` in its reading direction."""

    word_id: int
    text: str
    line: int
    x: float
    y: float
    width: float
    right_to_left: bool

    @property
    def letters(self) -> int:
        """Its letters, without the punctuation around them."""
        return max(len(re.sub(r"[^\w-]", "", self.text)), 1)

    @property
    def start(self) -> float:
        """Where its first letter begins, in its reading direction."""
        half = CHAR_ADVANCE / 2
        return self.x + self.width - half if self.right_to_left else self.x + half

    @property
    def centre_y(self) -> float:
        return self.y + LINE_PITCH / 2

    def point(self, letters: float) -> float:
        """The x ``letters`` letter widths into the word from its start."""
        step = -CHAR_ADVANCE if self.right_to_left else CHAR_ADVANCE
        return self.start + step * letters

    @property
    def is_function_word(self) -> bool:
        return self.text.strip(".,?").lower() in _FUNCTION_WORDS


class _Line(NamedTuple):
    """Where a run of words starts: its first box's top, first line number
    and first word number, and its indent from the margin."""

    top: float
    line: int
    word_id: int
    indent: float = 0.0


def layout(words: Sequence[str], at: _Line, *, right_to_left: bool) -> list[Box]:
    """Lay ``words`` out in lines from ``at``, wrapping at the right margin
    (the left one for right-to-left text)."""
    width = SCREEN_SIZE[0] - 2 * MARGIN - at.indent
    boxes: list[Box] = []
    used, line, top = 0.0, at.line, at.top
    for offset, word in enumerate(words):
        box_width = (len(word) + 1) * CHAR_ADVANCE
        if used and used + box_width > width:
            used, line, top = 0.0, line + 1, top + LINE_PITCH
        lead = MARGIN + at.indent + used
        x = SCREEN_SIZE[0] - lead - box_width if right_to_left else lead
        boxes.append(
            Box(at.word_id + offset, word, line, x, top, box_width, right_to_left)
        )
        used += box_width
    return boxes


def passage_boxes(text: Text) -> list[Box]:
    return layout(
        text.passage.split(),
        _Line(PASSAGE_TOP, 1, 1),
        right_to_left=text.right_to_left,
    )


def question_boxes(text: Text) -> tuple[list[Box], list[list[Box]]]:
    """The question's boxes and each answer's, every answer on its own line."""
    question = layout(
        text.question.split(),
        _Line(QUESTION_TOP, 1, 1),
        right_to_left=text.right_to_left,
    )
    answers: list[list[Box]] = []
    for index, answer in enumerate(text.answers):
        last = (answers[-1] if answers else question)[-1]
        answers.append(
            layout(
                answer.split(),
                _Line(
                    ANSWER_TOP + index * ANSWER_PITCH,
                    last.line + 1,
                    last.word_id + 1,
                    ANSWER_INDENT,
                ),
                right_to_left=text.right_to_left,
            )
        )
    return question, answers


# --- How one reading goes ---------------------------------------------------


@dataclass(frozen=True)
class Profile:
    """How a reader reads one text: the knobs the walk turns."""

    #: Median fixation duration on a five-letter content word, ms.
    median_ms: float
    #: Multiplies the chance of skipping a word.
    skip: float
    #: The chance of a regression after a fixation.
    regress: float
    #: Multiplies the chance of refixating a word.
    refix: float
    #: The chance a return sweep lands short of the line's first word.
    undershoot: float


def profile_for(reader: Reader, text: Text, condition: str) -> Profile:
    """``reader``'s profile on ``text``: in their first or second language,
    read for comprehension or skimmed, with their own speed."""
    native = (reader.group == "L1") == (text.language == "English")
    own = np.random.default_rng([SEED, READERS.index(reader)])
    speed, skip_bias, regress_bias = own.normal([1.0, 1.0, 1.0], [0.06, 0.1, 0.15])
    median, skip, regress, refix = (
        (220.0, 1.0, 0.05, 1.0) if native else (265.0, 0.5, 0.16, 1.5)
    )
    if condition == SKIMMING:
        median, skip, regress, refix = median * 0.88, skip * 1.7, regress * 0.5, 0.7
    return Profile(
        median_ms=median * speed,
        skip=skip * skip_bias,
        regress=max(regress * regress_bias, 0.0),
        refix=refix,
        undershoot=0.35 if native else 0.55,
    )


def answers_correctly(profile: Profile, rng: np.random.Generator) -> bool:
    """Whether the reader picks the right answer: slower, more careful
    readings are right more often."""
    chance = 0.97 - (profile.median_ms - 190.0) / 400.0 - 0.1 * (profile.skip > 1.3)
    return bool(rng.random() < chance)


class Fixation(NamedTuple):
    x: float
    y: float
    duration_ms: int


@dataclass
class _Walk:
    """One screen's fixations, laid down in reading order."""

    profile: Profile
    rng: np.random.Generator
    fixations: list[Fixation] = field(default_factory=list)

    def duration(self, box: Box, factor: float = 1.0) -> int:
        """A log-normal duration, longer for long words, shorter for function
        words, in whole 2 ms samples."""
        median = self.profile.median_ms * (1 + 0.04 * (box.letters - 5))
        if box.is_function_word:
            median *= 0.85
        drawn = median * factor * np.exp(self.rng.normal(0.0, 0.28))
        return int(np.clip(round(drawn / 2) * 2, 90, 640))

    def fixate(self, box: Box, at: float = 0.45, factor: float = 1.0) -> None:
        """A fixation on ``box``, landing about ``at`` of the way into it."""
        letters = box.letters
        landing = np.clip(
            at * letters + self.rng.normal(0.0, 0.15 * letters + 0.4),
            -0.4,
            letters + 0.4,
        )
        x = box.point(float(landing))
        y = box.centre_y - 2.0 + self.rng.normal(0.0, 3.5)
        self.fixations.append(
            Fixation(round(x, 1), round(y, 1), self.duration(box, factor))
        )

    def visit(self, box: Box) -> None:
        """A first-pass visit: one fixation, or two on a long word."""
        chance = min(
            max(0.04 + 0.05 * (box.letters - 5), 0.02) * self.profile.refix, 0.6
        )
        if self.rng.random() < chance:
            self.fixate(box, at=0.3, factor=0.85)
            self.fixate(box, at=0.72, factor=0.8)
        else:
            self.fixate(box)

    def skips(self, box: Box) -> bool:
        base = {1: 0.5, 2: 0.45, 3: 0.4, 4: 0.25, 5: 0.15, 6: 0.1}.get(
            box.letters, 0.05
        )
        if box.is_function_word:
            base += 0.1
        return bool(self.rng.random() < min(base * self.profile.skip, 0.8))

    def next_word(self, boxes: Sequence[Box], current: int) -> int:
        """The next word the eyes go to from ``current``: the next one, or
        past one or two skipped words on the same line."""
        target = current + 1
        skipped = 0
        while (
            target + 1 < len(boxes)
            and skipped < 2
            and boxes[target].line == boxes[current].line
            and self.skips(boxes[target])
        ):
            target += 1
            skipped += 1
        return target

    def regress(self, boxes: Sequence[Box], current: int, first: int) -> None:
        """Now and then, go back a word or few on the line, from ``first``
        (the line's first word) on, sometimes two words' worth."""
        if current <= first or self.rng.random() >= self.profile.regress:
            return
        target = max(current - int(self.rng.geometric(0.55)), first)
        self.fixate(boxes[target], at=0.5, factor=1.05)
        if target + 1 < current and self.rng.random() < 0.35:
            self.fixate(boxes[target + 1], factor=0.95)

    def return_sweep(self, boxes: Sequence[Box], first: int) -> None:
        """The jump to the next line's start: often short of it, on the
        second word, and corrected with a fixation on the first."""
        second = first + 1
        if (
            second < len(boxes)
            and boxes[second].line == boxes[first].line
            and self.rng.random() < self.profile.undershoot
        ):
            self.fixate(boxes[second], at=0.3, factor=0.65)
            self.fixate(boxes[first], at=0.5, factor=0.9)
        else:
            self.fixate(boxes[first], at=0.35)

    def read(self, boxes: Sequence[Box]) -> None:
        """Read ``boxes`` from the first to the last, line by line."""
        current = line_first = 0
        self.visit(boxes[0])
        while True:
            self.regress(boxes, current, line_first)
            target = self.next_word(boxes, current)
            if target >= len(boxes):
                return
            if boxes[target].line != boxes[current].line:
                self.return_sweep(boxes, target)
                line_first = target
            else:
                self.visit(boxes[target])
            current = target

    def choose(
        self, question: Sequence[Box], answers: Sequence[Sequence[Box]], chosen: int
    ) -> None:
        """Look the answers over, glancing back at the question now and then,
        and settle on ``chosen``."""
        for answer in answers:
            self.fixate(answer[0], at=0.5)
            if len(answer) > 1 and self.rng.random() < 0.6:
                self.fixate(answer[1], at=0.4, factor=0.9)
            if self.rng.random() < 0.15:
                self.fixate(question[int(self.rng.integers(len(question)))])
        self.fixate(answers[chosen][0], at=0.5, factor=1.2)


# --- One reading's tables ---------------------------------------------------


@dataclass(frozen=True)
class Trial:
    """One reading: who read which text, in which condition, in what order."""

    reader: Reader
    text: Text
    condition: str
    trial_index: int

    @property
    def key(self) -> tuple[str, str]:
        return self.reader.participant_id, self.text.text_id

    def seed(self) -> np.random.Generator:
        return np.random.default_rng(
            [SEED, READERS.index(self.reader), TEXTS.index(self.text)]
        )


def trials() -> list[Trial]:
    """Every reading: each reader reads every text once, in an order rotated
    per reader, and skims the texts whose position plus their own is odd."""
    out = []
    for r, reader in enumerate(READERS):
        order = TEXTS[r % len(TEXTS) :] + TEXTS[: r % len(TEXTS)]
        for position, text in enumerate(order, 1):
            condition = SKIMMING if (r + TEXTS.index(text)) % 2 else READING
            out.append(Trial(reader, text, condition, position))
    return out


def _saccade_ms(a: Fixation, b: Fixation) -> int:
    """A saccade's duration from its amplitude (the main sequence)."""
    degrees = float(np.hypot(b.x - a.x, b.y - a.y)) / PX_PER_DEGREE
    return int(round((21 + 2.2 * degrees) / 2) * 2)


def _onsets(fixations: Sequence[Fixation], start: int, blink_after: int) -> np.ndarray:
    """Each fixation's onset on the trial clock, from ``start``; a blink
    lengthens the gap after fixation ``blink_after`` (1-based)."""
    onsets = [start]
    for k in range(1, len(fixations)):
        gap = _saccade_ms(fixations[k - 1], fixations[k])
        if k == blink_after:
            gap += BLINK_MS
        onsets.append(onsets[-1] + fixations[k - 1].duration_ms + gap)
    return np.asarray(onsets, dtype=np.int64)


class _Screen(NamedTuple):
    screen_id: str
    screen_index: int
    boxes: list[Box]
    fixations: list[Fixation]


def screens(trial: Trial) -> tuple[_Screen, _Screen, bool]:
    """The trial's passage and question screens, and whether its reader
    answered correctly."""
    rng = trial.seed()
    profile = profile_for(trial.reader, trial.text, trial.condition)
    passage = _Walk(profile, rng)
    boxes = passage_boxes(trial.text)
    passage.read(boxes)
    question, answers = question_boxes(trial.text)
    correct = answers_correctly(profile, rng)
    others = [i for i in range(len(answers)) if i != trial.text.correct]
    chosen = trial.text.correct if correct else int(rng.choice(others))
    asked = _Walk(profile, rng)
    asked.read(question)
    asked.choose(question, answers, chosen)
    return (
        _Screen(PASSAGE, 1, boxes, passage.fixations),
        _Screen(
            QUESTION, 2, question + [b for a in answers for b in a], asked.fixations
        ),
        correct,
    )


def _drift(
    trial: Trial, screen: _Screen, times: np.ndarray, span: tuple[int, int]
) -> np.ndarray:
    """The vertical drift at ``times``: growing over the drifting reading's
    passage, none anywhere else."""
    if trial.key != DRIFT_READING or screen.screen_id != PASSAGE:
        return np.zeros(len(times))
    start, end = span
    return DRIFT_PX * (times - start) / max(end - start, 1)


def _min_jerk(tau: np.ndarray) -> np.ndarray:
    return tau**3 * (10 - 15 * tau + 6 * tau**2)


def _fixational_drift(k: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """A slow random walk of the eye during each fixation, ``(2, samples)``
    px, centred on the fixation so its samples still average to it."""
    walk = np.cumsum(rng.normal(0.0, 0.15, (2, len(k))), axis=1)
    counts = np.bincount(k)
    for axis in walk:
        axis -= (np.bincount(k, weights=axis) / np.maximum(counts, 1))[k]
    return walk


def _gaze(
    fixations: Sequence[Fixation], onsets: np.ndarray, rng: np.random.Generator
) -> pd.DataFrame:
    """500 Hz samples over one screen's fixations: a slow drift with noise
    during each, a minimum-jerk ramp between them that bows a little to one
    side, as saccades do."""
    ends = onsets + np.asarray([f.duration_ms for f in fixations])
    times = np.arange(onsets[0], ends[-1], SAMPLE_INTERVAL_MS, dtype=np.int64)
    k = np.searchsorted(onsets, times, side="right") - 1
    xs = np.asarray([f.x for f in fixations])
    ys = np.asarray([f.y for f in fixations])
    nxt = np.minimum(k + 1, len(fixations) - 1)
    gap = np.maximum(onsets[nxt] - ends[k], 1)
    tau = np.clip((times - ends[k]) / gap, 0.0, 1.0)
    moving = times >= ends[k]
    ramp = np.where(moving, _min_jerk(tau), 0.0)
    dx, dy = xs[nxt] - xs[k], ys[nxt] - ys[k]
    amplitude = np.maximum(np.hypot(dx, dy), 1.0)
    # Each saccade's sideways bow at its middle, in px, from its amplitude.
    bows = rng.normal(0.0, 0.025, len(fixations))
    bow = np.clip(bows[k] * amplitude, -20.0, 20.0) * np.sin(np.pi * tau) * moving
    wander = _fixational_drift(k, rng) + rng.normal(0.0, 0.5, (2, len(times)))
    return pd.DataFrame(
        {
            "timestamp_ms": times,
            "x": xs[k] + dx * ramp - dy / amplitude * bow + wander[0],
            "y": ys[k] + dy * ramp + dx / amplitude * bow + wander[1],
            "_in_blink": (times >= ends[k] + 10)
            & (times < onsets[nxt] - 12)
            & (k + 1 == BLINK_AFTER_FIXATION),
        }
    )


def _screen_tables(
    trial: Trial, screen: _Screen, start: int, rng: np.random.Generator
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One screen's fixation rows and raw gaze samples, from ``start`` ms."""
    blink = (
        BLINK_AFTER_FIXATION
        if (trial.key == BLINK_READING and screen.screen_id == PASSAGE)
        else 0
    )
    onsets = _onsets(screen.fixations, start, blink)
    durations = np.asarray([f.duration_ms for f in screen.fixations])
    span = (int(onsets[0]), int(onsets[-1] + durations[-1]))
    gaze = _gaze(screen.fixations, onsets, rng)
    if not blink:
        gaze["_in_blink"] = False
    gaze["y"] = gaze["y"] + _drift(trial, screen, gaze["timestamp_ms"].to_numpy(), span)
    middles = onsets + durations / 2
    fixations = pd.DataFrame(
        {
            "timestamp_ms": onsets,
            "duration_ms": durations,
            "x": [f.x for f in screen.fixations],
            "y": np.round(
                np.asarray([f.y for f in screen.fixations])
                + _drift(trial, screen, middles, span),
                1,
            ),
        }
    )
    return fixations, gaze


def _pupil(trial: Trial, times: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Pupil area in arbitrary tracker units: the reader's own size, a slow
    swing and a little noise."""
    base = 1150.0 + 60.0 * READERS.index(trial.reader)
    swing = 35.0 * np.sin(2 * np.pi * times / 9000.0)
    return np.round(base + swing + rng.normal(0.0, 1.5, len(times)))


class _TrialTables(NamedTuple):
    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame


def _trial_columns(trial: Trial, *, correct: bool) -> dict[str, Any]:
    """What every row of a reading says about it: who, which text, how."""
    return {
        "participant_id": trial.reader.participant_id,
        "trial_id": trial.text.text_id,
        "text_id": trial.text.text_id,
        "trial_index": trial.trial_index,
        "reader_group": trial.reader.group,
        "condition": trial.condition,
        "text_title": trial.text.title,
        "text_language": trial.text.language,
        "is_correct": correct,
    }


def _word_rows(screen: _Screen) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "screen_id": screen.screen_id,
            "screen_index": screen.screen_index,
            "word_id": [b.word_id for b in screen.boxes],
            "text": [b.text for b in screen.boxes],
            "line_idx": [b.line for b in screen.boxes],
            "x": [b.x for b in screen.boxes],
            "y": [b.y for b in screen.boxes],
            "width": [b.width for b in screen.boxes],
            "height": LINE_PITCH,
            "right_to_left": [b.right_to_left for b in screen.boxes],
            "stimulus_font_px": float(FONT_PX),
            "stimulus_font_family": FONT_FAMILY,
        }
    )


def trial_tables(trial: Trial) -> _TrialTables:
    """One reading's words, fixations and raw gaze, before the measures."""
    passage, question, correct = screens(trial)
    rng = np.random.default_rng(
        [SEED, READERS.index(trial.reader), TEXTS.index(trial.text), 1]
    )
    words, fixations, gaze = [], [], []
    start = 0
    for screen in (passage, question):
        fix, samples = _screen_tables(trial, screen, start, rng)
        start = (
            int(fix["timestamp_ms"].iloc[-1] + fix["duration_ms"].iloc[-1])
            + SCREEN_GAP_MS
        )
        for frame in (fix, samples):
            frame.insert(0, "screen_id", screen.screen_id)
            frame.insert(1, "screen_index", screen.screen_index)
        words.append(_word_rows(screen))
        fixations.append(fix)
        gaze.append(samples)
    row = _trial_columns(trial, correct=correct)
    words_frame = pd.concat(words, ignore_index=True)
    fix_frame = pd.concat(fixations, ignore_index=True)
    fix_frame.insert(2, "fixation_id", np.arange(1, len(fix_frame) + 1))
    gaze_frame = pd.concat(gaze, ignore_index=True)
    return _TrialTables(
        _with_columns(words_frame, row),
        _with_columns(fix_frame.assign(eye="R"), row),
        _raw_gaze_rows(trial, gaze_frame, rng),
    )


def _with_columns(frame: pd.DataFrame, columns: dict[str, Any]) -> pd.DataFrame:
    """``frame`` with ``columns`` first, the same on every row."""
    head = pd.DataFrame(dict.fromkeys(columns, None), index=frame.index)
    for name, value in columns.items():
        head[name] = value
    return pd.concat([head, frame], axis=1)


def _quarter_px(values: np.ndarray) -> np.ndarray:
    """Positions to a quarter pixel: a binary fraction, so each is exact as
    a float and the samples compress to a fraction of their 0.1 px size."""
    return np.round(values * 4) / 4


def _raw_gaze_rows(
    trial: Trial, gaze: pd.DataFrame, rng: np.random.Generator
) -> pd.DataFrame:
    """The samples as a tracker writes them: a position, the pupil,
    the eye, and nothing but the time during the blink."""
    blink = gaze.pop("_in_blink").to_numpy(dtype=bool)
    times = gaze["timestamp_ms"].to_numpy()
    pupil = _pupil(trial, times, rng)
    out = pd.DataFrame(
        {
            "participant_id": trial.reader.participant_id,
            "trial_id": trial.text.text_id,
            "screen_id": gaze["screen_id"],
            "screen_index": gaze["screen_index"].astype("int64"),
            "timestamp_ms": times,
            "x": _quarter_px(gaze["x"].to_numpy()),
            "y": _quarter_px(gaze["y"].to_numpy()),
            "pupil_area": pupil,
            "eye": "R",
        }
    )
    out.loc[blink, ["x", "y", "pupil_area"]] = np.nan
    return out


# --- The whole study --------------------------------------------------------


class ExampleTables(NamedTuple):
    """The study as its three files hold it."""

    words: pd.DataFrame
    fixations: pd.DataFrame
    raw_gaze: pd.DataFrame


def generate() -> ExampleTables:
    """Generate the whole study: the same tables on every call."""
    parts = [trial_tables(trial) for trial in trials()]
    words = pd.concat([p.words for p in parts], ignore_index=True)
    fixations = pd.concat([p.fixations for p in parts], ignore_index=True)
    raw_gaze = pd.concat([p.raw_gaze for p in parts], ignore_index=True)
    return ExampleTables(_with_measures(words, fixations), fixations, raw_gaze)


def _with_measures(words: pd.DataFrame, fixations: pd.DataFrame) -> pd.DataFrame:
    """``words`` with the reading measures the app computes from
    ``fixations``, under their own names, as a dataset brings them."""
    from ..analysis.measures import compute_per_word_measures
    from ..api import NAMES_CANONICAL, load_scanpath_data
    from .data_fields import READING_MEASURE_COLUMNS

    canonical = load_scanpath_data(words, fixations, names=NAMES_CANONICAL)
    measured = compute_per_word_measures(canonical.fixations, canonical.words)
    keys = ["participant_id", "trial_id", "screen_id", "word_id"]
    columns = [c for c in READING_MEASURE_COLUMNS if c in measured.columns]
    table = measured[keys + columns].copy()
    table["word_id"] = table["word_id"].astype("int64")
    for column in ("skip_flag", "regression_in_flag", "regression_out_flag"):
        if column in table:
            table[column] = table[column].astype("int64")
    return words.merge(table, on=keys, how="left", validate="one_to_one")


#: zstd at its strongest; the raw gaze's clock as deltas (one 2 ms step after
#: another) and its positions byte by byte, which keeps the samples small.
_ZSTD: dict[str, Any] = {"compression": "zstd", "compression_level": 19}
_PARQUET_OPTIONS: dict[str, dict[str, Any]] = {
    "raw_gaze": {
        **_ZSTD,
        "use_dictionary": ["participant_id", "trial_id", "screen_id", "eye"],
        "column_encoding": {
            "timestamp_ms": "DELTA_BINARY_PACKED",
            "screen_index": "DELTA_BINARY_PACKED",
            "x": "BYTE_STREAM_SPLIT",
            "y": "BYTE_STREAM_SPLIT",
            "pupil_area": "BYTE_STREAM_SPLIT",
        },
    }
}


def write(directory: Path = EXAMPLE_DIR) -> list[Path]:
    """Write :func:`generate`'s tables as Parquet into ``directory``."""
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for name, frame in zip(TABLES, generate(), strict=True):
        path = directory / f"{name}.parquet"
        frame.to_parquet(path, index=False, **_PARQUET_OPTIONS.get(name, _ZSTD))
        written.append(path)
    return written


def read_table(name: str) -> pd.DataFrame:
    """One of the study's tables (``words``, ``fixations`` or ``raw_gaze``),
    as the package ships it."""
    resource = resources.files("scanpath_studio").joinpath(
        "sample_data", "example_study", f"{name}.parquet"
    )
    with resources.as_file(resource) as path:
        if not path.is_file():
            raise FileNotFoundError(
                "The example study is missing from this installation. "
                "Reinstall Scanpath Studio."
            )
        return pd.read_parquet(path)


def read_tables() -> ExampleTables:
    """The study's three tables, as the package ships them."""
    return ExampleTables(*(read_table(name) for name in TABLES))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m scanpath_studio.dataio.example_study",
        description="Regenerate the example study's files.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=EXAMPLE_DIR,
        help="Where to write them (default: the package's own copy).",
    )
    args = parser.parse_args(argv)
    for path in write(args.out_dir):
        print(f"{path}  {path.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
