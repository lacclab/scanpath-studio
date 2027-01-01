"""The data panel beside the Scanpath figure and its link to the figure."""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st

from scanpath_studio.dataio.item_annotations import Item, make_mark
from scanpath_studio.shared.session_keys import SINGLE_DATA_PANEL
from scanpath_studio.ui import data_panel
from tests.conftest import find_keyed, keys_around

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"


def _words() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "word_id": [1, 2, 3],
            "text": ["the", "cat", "the"],
            "line_idx": [1, 1, 1],
            "x": [10.0, 60.0, 110.0],
            "y": [20.0, 20.0, 20.0],
            "width": [50.0, 50.0, float("nan")],
            "height": [30.0, 30.0, 30.0],
        }
    )


def _fixations() -> pd.DataFrame:
    # Out of reading order on purpose: the table lists them by onset.
    return pd.DataFrame(
        {
            "order_in_trial": [2, 1, 3],
            "timestamp_ms": [1300.0, 1000.0, 1600.0],
            "duration_ms": [250.0, 200.0, 180.0],
            "x": [70.25, 20.0, 400.0],
            "y": [30.0, 31.0, 30.0],
            "word_id": [2, 1, float("nan")],
        }
    )


def test_fixations_are_listed_in_reading_order_with_their_words():
    table = data_panel.fixation_table(_fixations(), _words())
    assert list(table["#"]) == [1, 2, 3]
    assert list(table["Onset (ms)"]) == [0.0, 300.0, 600.0]
    assert list(table["Word"][:2]) == ["the", "cat"]
    assert pd.isna(table["Word"][2])
    assert table["X"][1] == pytest.approx(70.2, abs=0.05)


def test_the_word_id_is_shown_as_the_data_spells_it():
    words = _words().assign(word_key=["w1", "w2", "w3"])
    table = data_panel.fixation_table(_fixations(), words)
    assert list(table["Word ID"][:2]) == ["w1", "w2"]
    assert list(data_panel.aoi_table(words)["Word ID"]) == ["w1", "w2", "w3"]


def test_each_word_box_is_its_own_row_even_when_the_word_repeats():
    table = data_panel.aoi_table(_words())
    assert list(table["Word"]) == ["the", "cat", "the"]
    boxes = data_panel.aoi_boxes(_words())
    assert boxes[0] == [10.0, 20.0, 60.0, 50.0]
    assert boxes[1] == [60.0, 20.0, 110.0, 50.0]
    # A box missing an edge can't be found in the figure.
    assert boxes[2] is None


def test_the_line_is_the_one_drawn_when_the_data_has_no_line_numbers():
    words = _words().assign(y=[20.0, 90.0, 90.0])
    assert set(words["line_idx"]) == {1}
    assert list(data_panel.aoi_table(words)["Line"]) == [1, 2, 2]
    unplaced = data_panel.aoi_table(words.assign(y=[20.0, 90.0, float("nan")]))
    assert list(unplaced["Line"][:2]) == [1, 2]
    assert pd.isna(unplaced["Line"][2])


def test_recorded_line_numbers_are_shown_as_they_are():
    words = _words().assign(y=[20.0, 90.0, 90.0], line_idx=[11, 12, 12])
    assert list(data_panel.aoi_table(words)["Line"]) == [11, 12, 12]


def test_empty_readings_give_empty_tables():
    assert data_panel.fixation_table(pd.DataFrame(), _words()).empty
    assert data_panel.aoi_table(pd.DataFrame()).empty
    assert data_panel.aoi_boxes(pd.DataFrame()) == []


def test_the_detail_line_reads_the_selected_row():
    fix = data_panel.fixation_table(_fixations(), _words())
    line = data_panel._detail(data_panel.PANEL_FIXATIONS, fix, [1])
    assert line.startswith("**Fixation 2**")
    assert "onset 300 ms" in line and "250 ms" in line and "“cat”" in line
    aois = data_panel.aoi_table(_words())
    assert "“cat”" in data_panel._detail(data_panel.PANEL_AOIS, aois, [1])
    assert "word box" in data_panel._detail(data_panel.PANEL_AOIS, aois, [])


def test_the_detail_line_sums_up_several_rows():
    fix = data_panel.fixation_table(_fixations(), _words())
    line = data_panel._detail(data_panel.PANEL_FIXATIONS, fix, [0, 1, 2])
    assert line.startswith("**3 fixations**")
    assert "total 630 ms" in line and "mean 210 ms" in line
    assert "“the”, “cat”" in line
    aois = data_panel.aoi_table(_words())
    # A repeated word is named once.
    line = data_panel._detail(data_panel.PANEL_AOIS, aois, [0, 1, 2])
    assert line == "**3 word boxes** · “the”, “cat”"


def _run_with_panel(table: str) -> AppTest:
    at = AppTest.from_file(str(APP), default_timeout=90)
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.session_state["tour_seen"] = True
    at.query_params["data_panel"] = table
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.mark.timeout(240)
def test_a_link_opens_the_panel_and_a_figure_click_selects_its_row():
    at = _run_with_panel("fixations")
    assert at.session_state[SINGLE_DATA_PANEL] == data_panel.PANEL_FIXATIONS
    frames = [df for df in at.dataframe if "Onset (ms)" in df.value.columns]
    assert frames, "the fixation table is drawn"
    n = len(frames[0].value)
    assert n > 2

    # The selection a click in the figure leaves (`test_a_figure_click_*`).
    at.session_state[data_panel.TABLE_KEYS[data_panel.PANEL_FIXATIONS]] = {
        "selection": {"rows": [2], "columns": [], "cells": []}
    }
    at.run()
    assert not at.exception, at.exception
    third = frames[0].value["#"].iloc[2]
    assert any(m.value.startswith(f"**Fixation {third}**") for m in at.markdown)


def test_a_figure_click_selects_its_row_and_scrolls_to_it(monkeypatch):
    """`on_pick_change`: the component reports the row a click landed on."""
    state: dict = {
        data_panel.LINK_COMPONENT_KEY: {
            "pick": {"table": "AOIs", "rows": [4], "nonce": 1}
        }
    }
    monkeypatch.setattr(data_panel.st, "session_state", state)
    data_panel._on_pick()
    assert state[data_panel.TABLE_KEYS["AOIs"]]["selection"]["rows"] == [4]
    assert state[data_panel._SCROLL_KEY] is True
    # The next run tells the browser which pick it knows of.
    assert state[data_panel._PICK_NONCE_KEY] == 1
    # A malformed report changes nothing.
    for pick in (
        {"table": "Saccades", "row": 1},
        {"table": "AOIs", "rows": [1, "2"]},
        {"table": "AOIs", "rows": 3},
    ):
        state[data_panel.LINK_COMPONENT_KEY] = {"pick": pick}
        data_panel._on_pick()
        assert state[data_panel.TABLE_KEYS["AOIs"]]["selection"]["rows"] == [4]


def test_a_box_or_lasso_selection_picks_rows_and_opens_the_panel(monkeypatch):
    """A selection drawn with the panel closed opens it on the picked rows."""
    state: dict = {
        SINGLE_DATA_PANEL: data_panel.PANEL_OFF,
        data_panel.LINK_COMPONENT_KEY: {
            "pick": {"table": "Fixations", "rows": [3, 1, 3], "nonce": 2}
        },
    }
    monkeypatch.setattr(data_panel.st, "session_state", state)
    data_panel._on_pick()
    assert state[SINGLE_DATA_PANEL] == data_panel.PANEL_FIXATIONS
    assert state[data_panel.TABLE_KEYS["Fixations"]]["selection"]["rows"] == [3, 1]
    assert state[data_panel._SCROLL_KEY] is True
    # A shape around nothing clears the selection and scrolls nowhere.
    state[data_panel.LINK_COMPONENT_KEY] = {"pick": {"table": "Fixations", "rows": []}}
    data_panel._on_pick()
    assert state[data_panel.TABLE_KEYS["Fixations"]]["selection"]["rows"] == []
    assert state[data_panel._SCROLL_KEY] is False
    # ... and leaves a closed panel closed.
    state[SINGLE_DATA_PANEL] = data_panel.PANEL_OFF
    data_panel._on_pick()
    assert state[SINGLE_DATA_PANEL] == data_panel.PANEL_OFF


def test_the_closed_link_sends_the_tables_fixation_order():
    table = data_panel.fixation_table(_fixations(), _words())
    orders = data_panel._reading_orders(_fixations())
    assert orders == data_panel._fixation_orders(table)
    assert data_panel._reading_orders(pd.DataFrame()) == []


@pytest.mark.timeout(240)
def test_the_toggle_closes_and_reopens_the_last_table():
    at = _run_with_panel("aois")
    assert any("Left" in df.value.columns for df in at.dataframe)
    toggle = at.button(key="data_panel_toggle")
    toggle.click().run()
    assert at.session_state[SINGLE_DATA_PANEL] == data_panel.PANEL_OFF
    assert not any("Left" in df.value.columns for df in at.dataframe)
    at.button(key="data_panel_toggle").click().run()
    assert at.session_state[SINGLE_DATA_PANEL] == data_panel.PANEL_AOIS


@pytest.mark.timeout(240)
def test_the_button_and_the_figure_keep_their_places_as_the_panel_opens():
    """The panel's button stays in the corner, and the figure stays in its
    column, so opening the panel moves neither in the page's tree."""

    def plot_path(at):
        _node, around = find_keyed(at, "tour_grp_plot")
        return [(block.type, getattr(block, "key", None)) for block in around]

    at = _run_with_panel("off")
    button = keys_around(at, "data_panel_toggle")
    figure = plot_path(at)
    assert "figure_tools" in button
    at.button(key="data_panel_toggle").click().run()
    assert not at.exception
    assert at.session_state[SINGLE_DATA_PANEL] == data_panel.PANEL_FIXATIONS
    assert keys_around(at, "data_panel_toggle") == button
    assert plot_path(at) == figure
    # The summary's ✏️ ends the trial row, right above the table.
    cells = keys_around(at, "iconpop_chip_fields")
    assert "tour_grp_trial_picker" in cells
    assert any(k.startswith("railbtn_single") for k in cells)


def test_onsets_are_rounded_not_truncated():
    fix = _fixations().assign(timestamp_ms=[1300.06, 1000.0, 1600.0])
    table = data_panel.fixation_table(fix, _words())
    assert math.isclose(table["Onset (ms)"][1], 300.1)


def test_a_fixation_the_data_gives_no_word_is_placed_in_its_word_box():
    """Fixations with x/y and no Word ID name the word box they fall in, as
    the reading measures place them; one outside every box names none."""
    ids = {"participant_id": "p1", "trial_id": "t1"}
    fix = _fixations().drop(columns="word_id").assign(**ids)
    table = data_panel.fixation_table(fix, _words().assign(**ids))
    assert list(table["Word"][:2]) == ["the", "cat"]
    assert list(table["Word ID"][:2]) == [1, 2]
    assert pd.isna(table["Word"][2])


@pytest.mark.parametrize(
    ("fixation_ids", "word_ids"),
    [
        ({}, {}),
        (
            {"participant_id": "p1", "trial_id": "t1", "screen_id": "s1"},
            {"participant_id": "p1", "trial_id": "t1"},
        ),
    ],
    ids=["no ids", "screen id in one table"],
)
def test_frames_that_cannot_be_matched_up_leave_the_word_blank(fixation_ids, word_ids):
    fix = _fixations().drop(columns="word_id").assign(**fixation_ids)
    table = data_panel.fixation_table(fix, _words().assign(**word_ids))
    assert len(table) == 3
    assert table["Word"].isna().all()


def test_a_fixations_flag_and_tags_are_columns_after_its_number():
    fixations = _fixations().assign(fixation_id=[20.0, 10.0, 30.0])
    plain = data_panel.fixation_table(fixations, _words())
    assert "Flagged" not in plain.columns
    marks = [make_mark("fixations", Item("20"), flagged=True, tags=["Blink"])]
    table = data_panel.fixation_table(fixations, _words(), marks=marks)
    assert list(table.columns[:3]) == ["#", "Flagged", "Tags"]
    # Reading order: fixation 10 first, then 20.
    assert list(table["Flagged"]) == [False, True, False]
    assert list(table["Tags"]) == [[], ["Blink"], []]


def test_each_fixation_names_its_word_as_an_aoi_row():
    # Reading order: order 1 is on word 1, order 2 on word 2, order 3 on none.
    words = _words().iloc[[1, 0, 2]].reset_index(drop=True)
    assert data_panel._fixation_words(words, _fixations()) == [1, 0, -1]


def test_a_copied_word_s_measures_come_only_when_asked(monkeypatch):
    state: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    assert data_panel._word_copy(_words(), _fixations()) is None
    state[data_panel._WORD_COPY_KEY] = (1, 7)
    reading = {"participant_id": "p", "trial_id": "t", "text_id": "x"}
    answer = data_panel._word_copy(
        _words().assign(**reading), _fixations().assign(**reading)
    )
    assert answer is not None and answer["nonce"] == 7
    header, values, _ = str(answer["text"]).split("\n")
    row = dict(zip(header.split("\t"), values.split("\t"), strict=True))
    assert row["word"] == "cat" and row["n_fixations"] == "1"
    assert data_panel._WORD_COPY_KEY not in state
