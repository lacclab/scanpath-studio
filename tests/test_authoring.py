from __future__ import annotations

import json

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio.dataio import sample_store
from scanpath_studio.dataio.data import load_sample_data
from scanpath_studio.figures.authoring import (
    DEFAULT_LAYOUT,
    SAMPLE_PASSAGE,
    apply_authoring_event,
    authored_fixations,
    authoring_json,
    default_events,
    edit_drawing,
    event_problems,
    layout_problems,
    layout_text,
    parse_authoring_document,
    reconcile_event_table,
    relayout,
    sample_reading_draft,
    sample_readings,
    unusable_event_rows,
)


def test_authored_geometry_uses_word_top_left_and_fixation_centres():
    words = layout_text("alpha beta", margin=70, character_width=10, word_height=20)
    assert words.iloc[0]["x"] == 70
    assert words.iloc[0]["y"] == 70
    events = default_events(words)
    assert events.iloc[0]["x"] == words.iloc[0]["x"] + words.iloc[0]["width"] / 2
    assert events.iloc[0]["y"] == words.iloc[0]["y"] + words.iloc[0]["height"] / 2
    # A center between two pixels goes to the next whole one.
    between = default_events(words.assign(width=25.0, y=70.4))
    assert between.iloc[0][["x", "y"]].tolist() == [83, 80]
    assert events["fixation_id"].tolist() == [1, 2]
    assert events["order_in_trial"].tolist() == [1, 2]


def test_explicit_and_blank_lines_are_preserved_before_automatic_wrap():
    words = layout_text(
        "alpha beta\n\ngamma delta",
        canvas_width=115,
        margin=10,
        character_width=10,
        line_height=40,
    )
    # beta wraps within source line 0; the blank source line then consumes its
    # own index before gamma, and delta wraps within source line 2.
    assert words["text"].tolist() == ["alpha", "beta", "gamma", "delta"]
    assert words["line_idx"].astype(int).tolist() == [0, 1, 3, 4]
    assert words["y"].tolist() == [10.0, 50.0, 130.0, 170.0]


def test_punctuation_stays_with_its_token_and_empty_stimulus_has_canonical_columns():
    words = layout_text("Hello, world!")
    assert words["text"].tolist() == ["Hello,", "world!"]
    empty = layout_text("")
    assert empty.empty
    assert list(empty.columns) == [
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
    ]


def test_public_authoring_build_and_schema_2_json_load_round_trip(tmp_path):
    words, fixations = sps.build_authored_scanpath("alpha beta")
    payload = authoring_json("alpha beta", default_events(words))
    path = tmp_path / "authored.json"
    path.write_text(payload, encoding="utf-8")
    loaded_words, loaded_fixations = sps.load_authored_scanpath(path)
    pd.testing.assert_frame_equal(loaded_words, words)
    pd.testing.assert_frame_equal(loaded_fixations, fixations)
    assert json.loads(payload)["schema"] == 2


def test_schema_1_migrates_without_changing_canonical_output():
    words = layout_text("alpha beta")
    legacy_events = default_events(words)[["word_id", "x", "y", "duration_ms"]]
    schema_1 = json.dumps(
        {
            "schema": 1,
            "text": "alpha beta",
            "fixations": legacy_events.to_dict("records"),
        }
    )
    document = parse_authoring_document(schema_1)
    assert document.schema == 2
    assert document.events["fixation_id"].tolist() == [1, 2]
    expected = authored_fixations(words, legacy_events)
    migrated = authored_fixations(words, document.events)
    pd.testing.assert_frame_equal(migrated, expected)


def test_schema_2_keeps_layout_settings_and_stable_ids():
    words = layout_text("alpha beta", canvas_width=500)
    events = default_events(words)
    events.loc[1, "fixation_id"] = 42
    payload = authoring_json("alpha beta", events, layout={"canvas_width": 500})
    document = parse_authoring_document(payload)
    assert document.layout["canvas_width"] == 500
    assert document.events["fixation_id"].tolist() == [1, 42]
    assert list(document.events.index) == [0, 1]


def test_xy_is_primary_and_target_word_is_optional():
    words = layout_text("alpha beta")
    events = default_events(words)
    events.loc[0, "word_id"] = None
    events.loc[0, ["x", "y"]] = [999.0, 777.0]
    fixations = authored_fixations(words, events)
    assert fixations.loc[0, ["x", "y"]].tolist() == [999.0, 777.0]
    assert pd.isna(fixations.loc[0, "word_id"])
    assert unusable_event_rows(words, events) == []


def test_blank_xy_uses_the_optional_target_word_centre():
    words = layout_text("alpha beta")
    events = default_events(words)
    events.loc[0, ["x", "y"]] = [None, None]
    fixation = authored_fixations(words, events).iloc[0]
    # The word is 65 px wide, so its center is half a pixel to the left.
    assert fixation[["x", "y"]].tolist() == [103, 86]


def test_a_word_number_read_as_text_can_be_reassigned_and_cleared():
    words = layout_text("alpha beta")
    events = default_events(words)
    events["word_id"] = events["word_id"].astype(str)
    edit = {"type": "update", "fixation_id": 1}
    changed = apply_authoring_event(events, {**edit, "word_id": 2})
    assert changed["word_id"].tolist() == [2, 2]
    cleared = apply_authoring_event(changed, {**edit, "word_id": None})
    assert pd.isna(cleared.at[0, "word_id"])
    assert cleared[["x", "y"]].equals(events[["x", "y"]])


def test_only_a_row_without_xy_or_valid_target_is_unusable():
    words = layout_text("alpha beta")
    events = default_events(words)
    events.loc[1, ["word_id", "x", "y"]] = [99, None, None]
    assert unusable_event_rows(words, events) == [2]
    assert "row 2" in " ".join(event_problems(words, events))
    assert len(authored_fixations(words, events)) == 1


def test_placing_a_timed_fixation_keeps_its_duration_and_advances_the_clock():
    words = layout_text("")
    events = default_events(words)
    for visit in ({"x": 230, "y": 140, "duration_ms": 410}, {"x": 500, "y": 300}):
        events = apply_authoring_event(events, {"type": "add", **visit})
    path = authored_fixations(words, events)
    assert path["duration_ms"].tolist() == [410, 220]
    assert path["timestamp_ms"].tolist() == [0, 410]


def _apply(events, words, **event):
    return apply_authoring_event(events, event, words)


def test_a_fixation_belongs_to_the_word_it_is_moved_to():
    words = layout_text("alpha beta")
    beta = {"x": words.x[1] + 5, "y": words.y[1] + 5}
    events = _apply(default_events(words), words, type="add", x=500, y=300)
    assert events.iloc[2].fixation_id == 3 and pd.isna(events.iloc[2].word_id)
    events = _apply(events, words, type="update", fixation_id=3, **beta)
    assert events.iloc[2][["x", "y", "word_id"]].tolist() == [*beta.values(), 2]
    # One coordinate typed in the table moves it as well.
    events = _apply(events, words, type="update", fixation_id=1, x=beta["x"])
    assert events.iloc[0].word_id == 2
    # A word picked by hand keeps the fixation where it is, and lasts until it
    # is moved again.
    events = _apply(events, words, type="update", fixation_id=3, word_id=1)
    assert events.iloc[2][["x", "y", "word_id"]].tolist() == [*beta.values(), 1]
    events = _apply(events, words, type="update", fixation_id=3, duration_ms=90)
    assert events.iloc[2].word_id == 1
    events = _apply(events, words, type="update", fixation_id=3, x=0, y=0)
    assert pd.isna(events.iloc[2].word_id)


def test_reordering_and_deleting_keep_the_ids_and_number_the_rest():
    words = layout_text("alpha beta gamma")
    events = default_events(words)
    events = _apply(events, words, type="update", fixation_id=3, order_in_trial=1)
    assert events["fixation_id"].tolist() == [3, 1, 2]
    assert events["order_in_trial"].tolist() == [1, 2, 3]
    assert authored_fixations(words, events)["word_id"].tolist() == [3, 1, 2]
    events = _apply(events, words, type="delete", fixation_id=1)
    assert events["fixation_id"].tolist() == [3, 2]
    assert events["order_in_trial"].tolist() == [1, 2]


@pytest.mark.parametrize(
    ("event", "why"),
    [
        ({"type": "add", "x": 1}, "Y needs to be"),
        ({"type": "add", "x": 1, "y": 1, "duration_ms": 0}, "above 0 ms"),
        ({"type": "update", "fixation_id": 1, "x": "left"}, "X needs to be"),
        ({"type": "update", "fixation_id": 1, "duration_ms": -5}, "above 0 ms"),
        ({"type": "update", "fixation_id": 1, "order_in_trial": 0}, "no valid order"),
        ({"type": "update", "fixation_id": 9, "x": 1}, "Fixation 9 no longer"),
        ({"type": "place_word", "word_id": 9}, "Word 9 no longer"),
        ({"type": "place_word", "word_id": 1, "x": 1, "y": 1}, "Width needs to be"),
        ({"type": "paint"}, "Unknown authoring event"),
    ],
)
def test_an_edit_that_makes_no_sense_is_refused(event, why):
    with pytest.raises(ValueError, match=why):
        edit_drawing(
            "alpha", DEFAULT_LAYOUT, default_events(layout_text("alpha")), event
        )


def test_a_moved_word_takes_over_the_fixations_under_it():
    text, layout = "alpha beta gamma", dict(DEFAULT_LAYOUT)
    words = layout_text(text)
    # The third fixation was given to "alpha" by hand.
    events = _apply(
        default_events(words), words, type="update", fixation_id=3, word_id=1
    )
    to_gamma = {"x": words.x[2], "y": words.y[2], "width": 80, "height": 40}
    layout, events = edit_drawing(
        text, layout, events, {"type": "place_word", "word_id": 2, **to_gamma}
    )
    moved = layout_text(text, **layout)
    assert moved.loc[1, list(to_gamma)].tolist() == list(to_gamma.values())
    assert moved.drop(index=1).equals(words.drop(index=1))
    # Nothing is under the second any more; no fixation moved.
    assert events["word_id"].fillna(0).tolist() == [1, 0, 1]
    assert events["x"].tolist() == default_events(words)["x"].tolist()
    layout, events = edit_drawing(text, layout, events, {"type": "reset_words"})
    assert layout == DEFAULT_LAYOUT
    assert events["word_id"].tolist() == [1, 2, 1]


@pytest.mark.parametrize(
    ("asked", "given"),
    [
        ((-50, -5, 65, 32), (0, 0, 65, 32)),
        ((9999, 9999, 65, 32), (1200 - 65, 480 - 32, 65, 32)),
        ((40, 50, 1, -3), (40, 50, 8, 8)),
        ((40, 50, 5000, 5000), (0, 0, 1200, 480)),
    ],
)
def test_a_word_box_stays_on_the_canvas_and_can_be_grabbed(asked, given):
    text, events = "alpha", default_events(layout_text("alpha"))
    box = dict(zip(("x", "y", "width", "height"), asked, strict=True))
    layout, _ = edit_drawing(
        text, DEFAULT_LAYOUT, events, {"type": "place_word", "word_id": 1, **box}
    )
    assert layout["word_boxes"] == {1: given}
    problems = layout_problems(
        layout_text(text, **layout), canvas_width=1200, margin=70, word_boxes={1: given}
    )
    assert problems == []


def test_the_path_can_be_cleared_or_started_over():
    text, layout = "alpha beta", dict(DEFAULT_LAYOUT)
    fresh = default_events(layout_text(text))
    events = _apply(fresh, layout_text(text), type="delete", fixation_id=1)
    _, again = edit_drawing(text, layout, events, {"type": "one_per_word"})
    assert again.equals(fresh)
    after, none = edit_drawing(text, layout, events, {"type": "clear"})
    assert none.empty and after == layout


def test_word_boxes_survive_a_draft_file_and_a_text_edit():
    layout = {**DEFAULT_LAYOUT, "word_boxes": {2: (300.5, 200.0, 40.0, 60.0)}}
    events = default_events(layout_text("one two three", **layout))
    payload = authoring_json("one two three", events, layout=layout)
    document = parse_authoring_document(payload)
    assert document.layout == layout
    draft = json.loads(payload)
    for words, _ in (
        sps.load_authored_scanpath(payload),
        sps.build_authored_scanpath(draft["text"], **draft["layout"]),
    ):
        assert words.loc[1, ["x", "y", "width"]].tolist() == [300.5, 200.0, 40.0]
    # "two" is now the fourth word, and goes with the text if it is deleted.
    after, _ = relayout(
        "one two three", layout, "Now then, one TWO, three", layout, events
    )
    assert after["word_boxes"] == {4: (300.5, 200.0, 40.0, 60.0)}
    after, _ = relayout("one two three", layout, "one three", layout, events)
    assert after == DEFAULT_LAYOUT


@pytest.mark.parametrize(
    "moved",
    [
        [1],
        {"a": [1, 2, 3, 4]},
        {"1": [1, 2]},
        {"1": [1, 2, 3, "x"]},
        {"1": [1, 2, 0, 4]},
    ],
)
def test_a_draft_with_unreadable_word_boxes_is_refused(moved):
    draft = {"schema": 2, "text": "one", "layout": {"word_boxes": moved}}
    with pytest.raises(ValueError, match="Word boxes need"):
        parse_authoring_document(json.dumps(draft))


def test_a_text_edit_moves_no_fixation_and_gives_each_the_word_under_it():
    old, new = "One cat sat down", "Now one cat sat"
    words = layout_text(old)
    # The last was given to "cat" by hand.
    events = _apply(
        default_events(words), words, type="update", fixation_id=4, word_id=2
    )
    _, after = relayout(old, DEFAULT_LAYOUT, new, DEFAULT_LAYOUT, events)
    assert after.drop(columns="word_id").equals(events.drop(columns="word_id"))
    assert after["word_id"].tolist() == [1, 2, 3, 3]
    _, blank = relayout(old, DEFAULT_LAYOUT, "", DEFAULT_LAYOUT, events)
    assert blank["word_id"].isna().all()


def test_duplicate_ids_and_orders_are_rejected_with_actionable_messages():
    words = layout_text("alpha beta")
    events = default_events(words)
    events.loc[1, "fixation_id"] = 1
    events.loc[1, "order_in_trial"] = 1
    problems = event_problems(words, events)
    assert any("Fixation id must be unique" in problem for problem in problems)
    assert any("Order must be unique" in problem for problem in problems)
    try:
        reconcile_event_table(events)
    except ValueError as exc:
        assert "duplicate: 1" in str(exc)
    else:  # pragma: no cover - a regression would make the assertion explain itself
        raise AssertionError("duplicate stable ids/orders were silently accepted")


def test_a_restored_file_comes_back_range_indexed():
    words = layout_text("alpha beta gamma")
    events = default_events(words).drop(index=1)
    restored = parse_authoring_document(authoring_json("alpha beta gamma", events))
    assert list(restored.events.index) == [0, 1]


def test_an_authoring_file_with_a_malformed_event_list_is_refused_cleanly():
    """The file reader shares the link's shape check: a mixed list is a
    `ValueError` with a reason, never a `TypeError` from inside pandas."""
    for fixations in ([{"x": 100}, 1], [[1, 2]], [{"x": [1]}], [{"note": "x"}]):
        payload = json.dumps({"schema": 2, "text": "alpha", "fixations": fixations})
        with pytest.raises(ValueError, match="Authored fixation"):
            parse_authoring_document(payload)
    with pytest.raises(ValueError, match="isn't a draft file"):
        parse_authoring_document("[1, 2]")


def test_authored_origin_and_canvas_follow_the_drawing_through_the_public_api():
    words, fixations = sps.build_authored_scanpath(
        "one two", canvas_width=900, right_to_left=True
    )
    assert words.x.iloc[0] > words.x.iloc[1]
    trial = ("author", "authored-1")
    for fig in (
        sps.plot_scanpath(words, fixations),
        sps.animate_scanpath(words, fixations),
        sps.compare_scanpaths(words, fixations, trial, trial),
    ):
        assert "synthetic data" in fig.layout.meta["illustration_reasons"]
        assert list(fig.layout.xaxis.range) == [0, 900]
    hidden = sps.compare_scanpaths(
        words, fixations, trial, trial, illustration_label="hide"
    )
    assert "illustration_reasons" not in (hidden.layout.meta or {})


def test_integer_coordinates_accept_a_fractional_drag_from_the_canvas():
    document = parse_authoring_document(
        '{"schema":2,"text":"a","fixations":[{"x":20,"y":30}]}'
    )
    updated = apply_authoring_event(
        document.events, {"type": "update", "fixation_id": 1, "x": 20.2, "y": 30.7}
    )
    assert updated.loc[0, ["x", "y"]].tolist() == [20.2, 30.7]


class TestSampleReadingDraft:
    """A Sample data reading's paragraph, opened as a drawing."""

    @pytest.mark.parametrize("reading", sample_readings())
    def test_the_words_are_the_screens_and_each_fixation_sits_in_its_word(
        self, reading
    ):
        text, layout, events = sample_reading_draft(*reading)
        drawn = layout_text(text, **layout)
        words, fixations = (
            table[
                (table["unique_trial_id"] == reading[1])
                & (table["part"] == SAMPLE_PASSAGE)
            ]
            for table in load_sample_data()
        )
        words = words.sort_values("IA_ID")
        assert drawn["text"].tolist() == words["IA_LABEL"].tolist()
        assert drawn["word_id"].tolist() == words["IA_ID"].tolist()
        # The screen's own lines: none wraps, though the drawing makes a
        # one-letter word wider.
        lines = words["IA_TOP"].rank(method="dense").to_numpy() - 1
        assert drawn["line_idx"].tolist() == lines.tolist()
        assert not layout_problems(
            drawn, canvas_width=layout["canvas_width"], margin=layout["margin"]
        )
        assert events["order_in_trial"].tolist() == list(range(1, len(events) + 1))
        assert events["duration_ms"].tolist() == (
            fixations.sort_values("CURRENT_FIX_INDEX")["CURRENT_FIX_DURATION"].tolist()
        )
        boxes = drawn.set_index("word_id")
        targeted = events.dropna(subset=["word_id"])
        assert len(targeted) > len(events) / 2
        half = layout["character_width"] / 2
        # A row of the screen's boxes can be a few pixels taller than the pitch.
        slack = 5
        for row in targeted.itertuples():
            box = boxes.loc[float(row.word_id)]
            # In its word, or in the half space either side the screen's box
            # held, on its word's line.
            assert box.x - half - 1 <= row.x <= box.x + box.width + half + 1
            assert box.y <= row.y < box.y + box.height + slack

    def test_every_paragraph_reading_is_offered(self):
        words, _ = load_sample_data()
        shown = words[words["part"] == SAMPLE_PASSAGE]
        assert {trial for _, trial in sample_readings()} == set(
            shown["unique_trial_id"]
        )

    def test_a_trial_is_named_with_or_without_its_reader(self):
        text, layout, events = sample_reading_draft("l7_183", "2_2_5_Ele")
        full = sample_reading_draft("l7_183", "l7_183_2_2_5_Ele")
        assert (text, layout) == full[:2]
        assert events.equals(full[2])

    def test_an_unknown_reading_is_refused(self):
        with pytest.raises(ValueError, match="no reading"):
            sample_reading_draft("p99", "2_2_5_Ele")

    def test_the_sample_data_not_downloaded_has_no_readings(self, monkeypatch):
        monkeypatch.setattr(sample_store, "sample_folder", lambda: None)
        assert sample_readings() == ()
        with pytest.raises(ValueError, match="no reading"):
            sample_reading_draft("l7_183", "2_2_5_Ele")

    def test_the_api_draft_plots(self):
        draft = sps.sample_reading_draft("l7_183", "2_2_5_Ele")
        assert parse_authoring_document(draft).text.startswith("Poland didn't")
        words, fixations = sps.load_authored_scanpath(draft)
        assert len(words) == 107
        assert len(fixations) == 81


def test_the_cli_writes_the_draft_render_reads(tmp_path, capsys):
    from scanpath_studio import cli

    out = tmp_path / "wolves.json"
    reading = ["l7_183", "2_2_5_Ele"]
    cli.main(["draft", "--sample", *reading, "-o", str(out)])
    words, fixations = sps.load_authored_scanpath(out)
    assert words["text"].iloc[0] == "Poland"
    assert len(fixations) > 10
    capsys.readouterr()
    cli.main(["draft", "--sample", *reading])
    assert json.loads(capsys.readouterr().out) == json.loads(out.read_text())
    with pytest.raises(SystemExit, match="no reading"):
        cli.main(["draft", "--sample", "p99", "2_2_5_Ele"])
