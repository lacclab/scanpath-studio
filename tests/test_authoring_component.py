"""The drawing canvas shows an edit before the app has answered it, so its
`assets/authoring/edits.js` must do to the drawing what `edit_drawing` does."""

import json
import random
import shutil
import subprocess

import pytest

from scanpath_studio.figures.authoring import (
    DEFAULT_DURATION_MS,
    DEFAULT_LAYOUT,
    MIN_CANVAS_HEIGHT,
    MIN_WORD_SIZE,
    canvas_size,
    default_events,
    edit_drawing,
    layout_text,
)
from scanpath_studio.shared import js_assets
from scanpath_studio.ui.authoring_component import _EVENT_FIELDS, _records

NODE = shutil.which("node")
TEXT = "A small bird landed on the windowsill"
_REPLAY = """
const { drawing, edits } = JSON.parse(require('fs').readFileSync(0));
let current = drawing;
console.log(JSON.stringify(edits.map(edit => current = applyEdit(current, edit))));
"""


def _drawing(layout, events):
    ids = ("fixation_id", "order_in_trial", "word_id")
    words = layout_text(TEXT, **layout)
    canvas_width, canvas_height = canvas_size(words, layout)
    words = words[["word_id", "x", "y", "width", "height"]]
    return {
        "canvas_width": canvas_width,
        "canvas_height": canvas_height,
        "min_canvas_height": MIN_CANVAS_HEIGHT,
        "margin": layout["margin"],
        "min_word_size": MIN_WORD_SIZE,
        "default_duration_ms": DEFAULT_DURATION_MS,
        "words": _records(words, ids),
        "events": _records(events[_EVENT_FIELDS].reset_index(drop=True), ids),
    }


def _random_edits(rng, count):
    """Edits a person can make; positions are often on a word."""
    ids = list(range(1, 8))
    boxes = layout_text(TEXT)
    for number in range(count):
        box = boxes.iloc[rng.randrange(len(boxes))]
        x, y = box.x + rng.randrange(0, 90, 10), box.y + rng.choice([0, 10, 300])
        place = {"x": float(x), "y": float(y)}
        fixation = {"type": "update", "fixation_id": rng.choice(ids)}
        word = {"type": "place_word", "word_id": rng.randrange(1, 8)}
        choices = [
            {"type": "add", "fixation_id": max(ids) + 2, **place, "duration_ms": 220.0},
            {**fixation, **place},
            {**fixation, "x": place["x"]},
            {**fixation, "duration_ms": float(rng.randrange(1, 900))},
            {**fixation, "word_id": rng.choice([None, 1, 5])},
            {**fixation, "order_in_trial": rng.randrange(1, 12)},
            {**word, **place, "width": 70.5, "height": 32.0},
            {**word, "x": 90, "y": -20, "width": 5000, "height": 3},
            {**word, "x": 90, "y": 5000, "width": 30, "height": 40},
            {"type": "one_per_word"},
        ]
        edit = {**rng.choice(choices), "number": number + 1}
        if len(ids) > 4 and rng.random() < 0.1:
            edit = {**fixation, "type": "delete", "number": number + 1}
            ids.remove(edit["fixation_id"])
        if edit["type"] == "add":
            ids.append(edit["fixation_id"])
        if edit["type"] == "one_per_word":
            yield {"type": "clear", "number": number + 1}
            ids[:] = range(1, len(boxes) + 1)
        yield edit


@pytest.mark.skipif(NODE is None, reason="needs node to run the canvas's JavaScript")
@pytest.mark.parametrize("seed", range(3))
def test_the_canvas_edits_a_drawing_as_the_app_does(seed):
    layout, events = dict(DEFAULT_LAYOUT), default_events(layout_text(TEXT))
    edits = list(_random_edits(random.Random(seed), 60))
    done = subprocess.run(
        [NODE, "-e", js_assets.read("authoring/edits.js") + _REPLAY],
        input=json.dumps({"drawing": _drawing(layout, events), "edits": edits}),
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    for edit, shown in zip(edits, json.loads(done.stdout), strict=True):
        layout, events = edit_drawing(TEXT, layout, events, edit)
        expected = _drawing(layout, events)
        assert shown["events"] == expected["events"], edit
        # An answer is compared as text, field order included.
        assert [list(e) for e in shown["events"]] == [
            list(e) for e in expected["events"]
        ]
        assert shown["words"] == expected["words"], edit
        assert shown["canvas_height"] == expected["canvas_height"], edit
