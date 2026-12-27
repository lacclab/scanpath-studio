"""Dataset drafts retain each reading's identity, geometry and clock."""

import json
from dataclasses import replace

import pandas as pd
import pytest

from scanpath_studio import api, cli
from scanpath_studio.figures.authored_trials import (
    AuthoredTrial,
    parse_trials,
    trial_canvas,
    trial_frames,
    trials_json,
)
from scanpath_studio.figures.authoring import (
    DEFAULT_LAYOUT,
    default_events,
    layout_text,
    parse_authoring_document,
)


def _reading():
    text = "one two"
    return AuthoredTrial(text, dict(DEFAULT_LAYOUT), default_events(layout_text(text)))


def test_simple_drafts_still_open_in_the_single_drawing_reader():
    legacy = '{"schema":1,"text":"one two","fixations":[{"word_id":2}]}'
    [trial] = parse_trials(legacy)
    assert trial.layout == DEFAULT_LAYOUT
    assert trial.events["fixation_id"].tolist() == [1]
    simple = trials_json([trial])
    assert json.loads(simple)["schema"] == 2
    assert parse_authoring_document(simple).text == "one two"
    named = trials_json([replace(trial, trial_name="Practice")])
    assert json.loads(named)["schema"] == 3
    assert parse_trials(named)[0].trial_name == "Practice"
    with pytest.raises(ValueError, match="newer version"):
        parse_authoring_document(named)


def test_drawings_share_word_numbers_but_resolve_locations_and_clocks_locally():
    trial = _reading()
    rtl = AuthoredTrial(
        "אחת שתיים",
        {**DEFAULT_LAYOUT, "canvas_width": 900, "right_to_left": 1},
        pd.DataFrame(
            [
                {"word_id": 2, "order_in_trial": 2},
                {"word_id": 1, "order_in_trial": 1, "duration_ms": 123},
            ]
        ),
        trial_id="b",
        text_id="other",
        condition="Practice",
    )
    words, fixations = api.load_authored_scanpath(trials_json([trial, rtl]))
    assert fixations["timestamp_ms"].tolist() == [0, 220, 0, 123]
    assert fixations["fixation_id"].tolist() == [1, 2, 2, 1]
    assert words["word_id"].tolist() == fixations["word_id"].tolist() == [1, 2, 1, 2]
    # Each on its own word's center, to the nearest whole pixel.
    assert fixations["x"].tolist() == [90, 142, 811, 746]
    assert fixations["condition"].iloc[-1] == words["condition"].iloc[-1] == "Practice"
    assert fixations["text_id"].tolist() == words["text_id"].tolist()
    assert trial_canvas([trial, rtl]) == (1200, 480)
    fig = api.plot_scanpath(words, fixations, trial="b")
    assert "synthetic data" in fig.layout.meta["illustration_reasons"]
    assert list(fig.layout.xaxis.range) == [0, 1200]


def test_a_blank_canvas_does_not_borrow_the_other_trials_words():
    blank = AuthoredTrial(
        "",
        dict(DEFAULT_LAYOUT),
        pd.DataFrame([{"word_id": 1, "x": 300, "y": 80}]),
        trial_id="free",
        text_id="blank",
    )
    words, fixations = trial_frames([blank, _reading()])
    assert words["trial_id"].unique().tolist() == ["authored-1"]
    assert pd.isna(fixations["word_id"].iloc[0])
    assert fixations["x"].iloc[0] == 300
    assert set(api.list_trials(words, fixations)["trial_id"]) == {"free", "authored-1"}


def test_numeric_strings_and_missing_ids_share_an_editable_numeric_column():
    payload = json.dumps(
        {
            "schema": 2,
            "text": "a b",
            "fixations": [
                {"word_id": "2", "fixation_id": "3", "order_in_trial": "1"},
                {"word_id": "1"},
            ],
        }
    )
    [trial] = parse_trials(payload)
    assert trial.events["fixation_id"].tolist() == [3, 4]
    assert trial.events["order_in_trial"].tolist() == [1, 2]
    assert trial.events["word_id"].tolist() == [2, 1]


def test_the_cli_lists_and_renders_two_readers_of_the_same_text(tmp_path, capsys):
    trial = _reading()
    second = replace(trial, participant_id="p02", trial_name="Second reading")
    source = tmp_path / "readings.json"
    source.write_text(trials_json([trial, second]), encoding="utf-8")
    args = ["render", "--authoring", str(source)]
    cli.main([*args, "--list-trials"])
    listing = capsys.readouterr().out
    assert listing.count("authored-1") == 2 and "p02" in listing
    page = tmp_path / "second.html"
    cli.main([*args, "-p", "p02", "-t", "authored-1", "-o", str(page)])
    assert "participant=p02 trial=authored-1" in capsys.readouterr().err
    assert page.is_file()


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"trial_id": "authored-1"}, "occurs twice"),
        ({"text": "other"}, "two different passages"),
        ({"participant_id": " "}, "participant_id"),
        ({"condition": ["A"]}, "condition"),
        ({"fixations": [{"x": [1]}]}, "Trial 2"),
        ({"fixations": [{"order_in_trial": "abc"}]}, "order_in_trial"),
        ({"layout": {"invalid": True}}, "Trial 2"),
    ],
)
def test_a_bad_second_trial_refuses_the_whole_draft(change, reason):
    first = _reading()
    draft = json.loads(trials_json([first, replace(first, trial_id="second")]))
    draft["trials"][1].update(change)
    with pytest.raises(ValueError, match=reason):
        parse_trials(json.dumps(draft))
