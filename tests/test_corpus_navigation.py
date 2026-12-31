"""Corpus destinations, nested profiles and previously published bookmarks."""

from __future__ import annotations

import functools
import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from scanpath_studio import api
from scanpath_studio.analysis.aggregation import MEASURES
from scanpath_studio.dataio.data import TEXT_ID_MAPPED
from scanpath_studio.shared.constants import VIEW_CORPUS
from scanpath_studio.ui import corpus_tab, dialogs
from tests.conftest import APP_SCRIPT, editor_key, pin_view


def _bookmarked(**query):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    at._page_hash = calc_hash("corpus-analysis")
    at.query_params.update(query)
    return at


@pytest.mark.parametrize(
    ("section", "destination"),
    [
        ("Per text", "Texts"),
        ("Per participant", "Participants"),
        ("Groups", "Groups"),
        ("Per sentence", "Sentences"),
    ],
)
def test_legacy_section_bookmarks_select_their_parent_destination(section, destination):
    at = _bookmarked(corpus_subtab=section).run()
    assert not at.exception
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value
        == destination
    )
    assert at.session_state["corpus_subtab"] == section
    assert at.query_params["corpus_subtab"] == section
    if section in ("Per text", "Per participant"):
        profile_measure = "ptext_measure" if section == "Per text" else "prdr_measure"
        at.selectbox(key=editor_key(at, profile_measure)).select(
            MEASURES["ffd"].label
        ).run()
        address = dict(at.query_params)
        at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
            "Groups"
        ).run()
        assert (
            at.selectbox(key=editor_key(at, "cmp_measure")).value
            == MEASURES["ffd"].label
        )
        at.query_params.clear()
        at.query_params.update(address)
        at.run()
        at.button(key="corpus_back_to_summary").click().run()
        assert not at.exception
        assert (
            at.segmented_control(key=editor_key(at, "corpus_destination")).value
            == destination
        )
        assert at.session_state["corpus_subtab"] == "Overview"
        assert "corpus_subtab" not in at.query_params


@pytest.mark.parametrize(
    ("group", "picker", "measure_key"),
    [
        ("Text", "ptext_text", "ptext_measure"),
        ("Participant", "prdr_pid", "prdr_measure"),
    ],
)
def test_profile_opens_before_selecting_a_summary_point(group, picker, measure_key):
    measure = MEASURES["ffd"].label
    at = _bookmarked(corpus_group_by=group, corpus_measure=measure).run()
    assert (
        at.selectbox(key=editor_key(at, f"corpus_inspect_{group.lower()}")).value
        is None
    )
    at.button(key="corpus_open_profile").click().run()
    assert not at.exception
    assert at.selectbox(key=editor_key(at, picker)).value
    assert at.selectbox(key=editor_key(at, measure_key)).value == measure


@pytest.mark.parametrize("choice", ["SD", "None"])
def test_overview_bookmark_preserves_the_spread_and_omits_default_range(choice):
    at = _bookmarked(corpus_spread=choice).run()
    spread = at.selectbox(key=editor_key(at, "corpus_spread"))
    assert spread.value == at.query_params["corpus_spread"] == choice
    spread.select("Range").run()
    assert "corpus_spread" not in at.query_params
    assert at.selectbox(key=editor_key(at, "corpus_spread")).value == "Range"


def test_browser_history_reopens_the_summary_profile_and_measure(experimental_off):
    measure = MEASURES["ffd"].label
    at = _bookmarked(
        corpus_group_by="Participant", corpus_measure=measure, keep=["a", "b"]
    ).run()
    assert not at.exception
    chooser = at.segmented_control(key=editor_key(at, "corpus_destination"))
    assert chooser.options == ["Texts", "Participants", "Groups"]
    assert chooser.value == "Participants"
    assert at.selectbox(key=editor_key(at, "corpus_measure")).value == "ffd"
    summary_link = dict(at.query_params)
    participant = at.selectbox(key=editor_key(at, "corpus_inspect_participant"))
    participant.select(participant.options[-1]).run()
    at.button(key="corpus_open_profile").click().run()
    assert not at.exception
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value
        == "Participants"
    )
    assert at.selectbox(key=editor_key(at, "prdr_measure")).value == measure
    profile_link = dict(at.query_params)
    assert profile_link == {
        k: v for k, v in summary_link.items() if k != "corpus_group_by"
    } | {"corpus_subtab": "Per participant"}
    at.selectbox(key=editor_key(at, "prdr_measure")).select(MEASURES["tfd"].label).run()
    assert "corpus_measure" not in at.query_params
    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        "Groups"
    ).run()
    assert at.session_state["corpus_subtab"] == "Groups"
    for address, section in (
        (profile_link, "Per participant"),
        (summary_link, "Overview"),
    ):
        at.query_params.clear()
        at.query_params.update(address)
        at.run()
        assert not at.exception
        assert at.session_state["corpus_subtab"] == section
        assert (
            at.segmented_control(key=editor_key(at, "corpus_destination")).value
            == "Participants"
        )
        assert at.query_params == address
        if section == "Per participant":
            assert at.selectbox(key=editor_key(at, "prdr_measure")).value == measure

    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        "Groups"
    ).run()
    assert at.session_state["cmp_measure"] == measure
    assert at.query_params["keep"] == ["a", "b"]
    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        "Texts"
    ).run()
    assert at.session_state["corpus_subtab"] == "Overview"
    assert at.selectbox(key=editor_key(at, "corpus_measure")).value == "ffd"
    at.session_state["corpus_subtab"] = (
        "Per participant"  # A tutorial opens its detailed view.
    )
    at.run()
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value
        == "Participants"
    )
    assert at.query_params["corpus_subtab"] == "Per participant"


@pytest.mark.parametrize(
    ("section", "measure_key", "measure"),
    [
        ("Groups", "cmp_measure", "sacc_amp"),
        ("Per participant", "prdr_measure", "fix_dur"),
    ],
)
def test_detail_bookmark_restores_a_fixation_measure_while_the_summary_keeps_its_word_measure(
    section, measure_key, measure, experimental_off
):
    word_measure = MEASURES["ffd"].label
    fixation_measure = MEASURES[measure].label
    words, fix = api.load_sample_data(names="canonical")

    def open_source(**query):
        at = _bookmarked(**query)
        at.session_state["data_source_choice"] = "Recorded amplitudes"
        at.session_state["_datasets"] = {
            "Recorded amplitudes": {
                "words": words,
                "fixations": fix.assign(saccade_amplitude=4.0),
                "raw_gaze": pd.DataFrame(),
            }
        }
        return at.run()

    at = open_source(corpus_subtab=section, corpus_measure=word_measure)
    at.selectbox(key=editor_key(at, measure_key)).select(fixation_measure).run()
    assert not at.exception
    assert at.query_params["corpus_measure"] == measure
    fresh = open_source(**at.query_params)
    assert not fresh.exception
    assert fresh.selectbox(key=editor_key(fresh, measure_key)).value == fixation_measure
    if section == "Per participant":
        fresh.segmented_control(key=editor_key(fresh, "corpus_destination")).set_value(
            "Groups"
        ).run()
        assert (
            fresh.selectbox(key=editor_key(fresh, "cmp_measure")).value
            == fixation_measure
        )
        at.session_state["cmp_view"] = "Difference word profile"
        at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
            "Groups"
        ).run()
        assert not at.exception
        assert at.selectbox(key=editor_key(at, "cmp_measure")).value == word_measure
        assert at.query_params["corpus_measure"] == "ffd"
    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        "Texts"
    ).run()
    summary = at.selectbox(key=editor_key(at, "corpus_measure"))
    assert summary.value == "ffd"
    assert fixation_measure not in summary.options
    assert at.query_params["corpus_measure"] == "ffd"


def test_without_text_ids_participants_open_first_and_one_reading_can_still_be_inspected(
    experimental_off,
):
    words, fix = api.load_sample_data(names="canonical")
    first = words.iloc[0]
    reading = {"participant_id": first.participant_id, "trial_id": first.trial_id}
    at = _bookmarked()
    at.session_state["data_source_choice"] = "One reading"
    at.session_state["_datasets"] = {
        "One reading": {
            "words": words[words[list(reading)].eq(reading).all(axis=1)].assign(
                **{TEXT_ID_MAPPED: False}
            ),
            "fixations": fix[fix[list(reading)].eq(reading).all(axis=1)],
            "raw_gaze": pd.DataFrame(),
        }
    }
    at.run()
    assert not at.exception
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value
        == "Participants"
    )
    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        "Texts"
    ).run()
    assert not at.exception
    assert at.query_params["corpus_subtab"] == "Per text"
    assert at.selectbox(key=editor_key(at, "ptext_text")).value


def test_corpus_tutorial_opens_a_word_profile_and_returns_to_texts(experimental_off):
    at = _bookmarked(corpus_subtab="Groups")
    at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.TaskGuides()
    at.run()
    at.button(key="tutorial_start_explore_corpus").click().run()
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value == "Texts"
    )
    assert at.session_state["corpus_subtab"] == "Overview"
    at.button(key="tutorial_next").click().run()
    assert at.selectbox(key=editor_key(at, "ptext_text")).value
    assert at.query_params["corpus_subtab"] == "Per text"
    at.button(key="tutorial_back").click().run()
    assert not at.exception
    assert at.session_state["corpus_subtab"] == "Overview"
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value == "Texts"
    )


def _visit(at, url_path: str):
    """Follow a nav entry: Streamlit drops the page's query parameters."""
    at._page_hash = calc_hash(url_path)
    at.query_params.clear()
    return at.run()


@pytest.mark.parametrize("elsewhere", ["scanpath", "data"])
def test_returning_from_another_view_keeps_the_corpus_route(elsewhere):
    at = _bookmarked().run()
    at.selectbox(key=editor_key(at, "corpus_measure")).select("ffd").run()
    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        "Participants"
    ).run()
    address = {k: v for k, v in at.query_params.items() if k.startswith("corpus_")}
    assert address["corpus_group_by"] == "Participant"

    _visit(at, elsewhere)
    _visit(at, "corpus-analysis")
    assert not at.exception
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value
        == "Participants"
    )
    assert at.selectbox(key=editor_key(at, "corpus_measure")).value == "ffd"
    assert dict(at.query_params) == address

    # Browser history inside Corpus Analysis still moves the route.
    at.query_params.clear()
    at.run()
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value == "Texts"
    )


def test_the_chosen_stimulus_version_survives_another_view(experimental_off):
    words, fix = api.load_sample_data(names="canonical")
    texts = ("2_1_1_Ele", "2_1_2_Ele")
    for text in texts:
        rows = words["unique_text_id"].eq(text)
        second = rows & words["participant_id"].ne(
            words.loc[rows, "participant_id"].iloc[0]
        )
        words.loc[second, "x"] += 50  # The second reader saw the words moved.
    at = _bookmarked(corpus_subtab="Per text")
    at.session_state["data_source_choice"] = "Two layouts"
    at.session_state["_datasets"] = {
        "Two layouts": {"words": words, "fixations": fix, "raw_gaze": pd.DataFrame()}
    }
    at.run()

    def open_text(text):
        picker = at.selectbox(key=editor_key(at, "ptext_text"))
        picker.select(next(o for o in picker.options if o.startswith(text))).run()
        assert not at.exception
        return at.selectbox(key=editor_key(at, "ptext_stimulus_revision"))

    at.selectbox(key=editor_key(at, "ptext_view")).select(
        "Measure on the stimulus"
    ).run()
    version = open_text(texts[0])
    assert version.value is None and len(version.options) == 2
    version.select(version.options[1]).run()
    chosen = at.selectbox(key=editor_key(at, "ptext_stimulus_revision")).value

    # Data Management, since a first visit to Scanpath moves the text to its trial.
    _visit(at, "data")
    _visit(at, "corpus-analysis")
    assert not at.exception
    assert at.selectbox(key=editor_key(at, "ptext_stimulus_revision")).value == chosen

    # Another text's versions do not include the one chosen for the first.
    assert open_text(texts[1]).value is None


def test_a_help_action_bounces_back_to_the_open_profile():
    at = _bookmarked().run()
    at.button(key="corpus_open_profile").click().run()
    at.selectbox(key=editor_key(at, "ptext_measure")).select(
        MEASURES["ffd"].label
    ).run()
    assert at.session_state["corpus_subtab"] == "Per text"

    _visit(at, "help-about")
    assert not at.exception
    assert at.session_state["corpus_subtab"] == "Per text"
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value == "Texts"
    )
    assert (
        at.selectbox(key=editor_key(at, "ptext_measure")).value == MEASURES["ffd"].label
    )
    assert at.query_params["corpus_subtab"] == "Per text"


def test_ambiguous_measure_labels_do_not_select_a_bookmark(monkeypatch):
    from dataclasses import replace

    from scanpath_studio.ui import corpus_navigation

    shared = MEASURES["ffd"].label
    measures = {**MEASURES, "tfd": replace(MEASURES["tfd"], label=shared)}
    monkeypatch.setattr(corpus_navigation, "MEASURES", measures)
    assert corpus_navigation._measure_by_label(shared) is None
    assert (
        corpus_navigation._measure_by_label(MEASURES["skip"].label) == MEASURES["skip"]
    )


def test_late_measure_edit_cannot_change_the_next_charts_bookmark(monkeypatch):
    import streamlit as st
    from streamlit.proto.WidgetStates_pb2 import WidgetStates

    from scanpath_studio.ui import corpus_tab

    at = _bookmarked(corpus_subtab="Per text").run()
    previous = at.selectbox(key=editor_key(at, "ptext_measure"))
    old = previous.select(MEASURES["ffd"].label)._widget_state
    next_chart = (
        at.selectbox(key=editor_key(at, "ptext_view"))
        .select("Word × participant heatmap")
        ._widget_state
    )
    with monkeypatch.context() as patch:
        patch.setattr(corpus_tab, "_measure_picker", lambda *args, **kwargs: st.stop())
        at._run(WidgetStates(widgets=[next_chart]))
    at._run(WidgetStates(widgets=[old]))
    assert not at.exception
    current = at.selectbox(key=editor_key(at, "ptext_measure"))
    assert current.value == MEASURES["tfd"].label
    current.select(MEASURES["ffd"].label).run()
    assert at.query_params["corpus_measure"] == "ffd"


@pytest.mark.parametrize("group,prefix", [("Text", "ptext"), ("Participant", "prdr")])
def test_profile_reads_the_choices_submitted_with_the_open_button(group, prefix):
    at = _bookmarked(corpus_subtab="Overview", corpus_group_by=group).run()
    at.selectbox(key=editor_key(at, "corpus_measure")).select("skip")
    at.selectbox(key=editor_key(at, "corpus_spread")).select("SD")
    at.button(key="corpus_open_profile").click().run()
    assert not at.exception
    assert (
        at.selectbox(key=editor_key(at, f"{prefix}_measure")).value
        == MEASURES["skip"].label
    )
    at.button(key="corpus_back_to_summary").click().run()
    assert at.selectbox(key=editor_key(at, "corpus_spread")).value == "SD"
    assert at.query_params["corpus_spread"] == "SD"


@pytest.mark.timeout(300)
@pytest.mark.parametrize("experimental", [False, True], ids=["off", "on"])
def test_per_text_rates_on_a_dataset_without_flags(tmp_path, monkeypatch, experimental):
    """A dataset that brings no skip or regression flag shows no rate on Per
    text, unless the computed measures are on: then the rates are computed
    from the fixations, and the view says so."""
    import scanpath_studio.api as sps
    from scanpath_studio.dataio import persistence
    from scanpath_studio.dataio.data import read_sample_tables
    from scanpath_studio.shared.constants import EXPERIMENTAL_ENV_VAR

    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    if experimental:
        monkeypatch.setenv(EXPERIMENTAL_ENV_VAR, "1")
    else:
        monkeypatch.delenv(EXPERIMENTAL_ENV_VAR, raising=False)
    words, fixations = (
        frame[frame["part"].eq("Paragraph")].drop(columns=["part", "screen_index"])
        for frame in read_sample_tables()
    )
    words = words.drop(
        columns=[c for c in words.columns if "SKIP" in c or "REGRESSION" in c]
    )
    sps.add_dataset("No flags", words, fixations)
    # The recipe is built when its button is clicked, which AppTest cannot do:
    # record what the button's callable is bound to, then build it from that.
    bound: list = []

    def recording_partial(func, *args, **kwargs):
        if func is corpus_tab._recipe_json:
            bound.append(args)
        return functools.partial(func, *args, **kwargs)

    monkeypatch.setattr(corpus_tab, "partial", recording_partial)

    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    pin_view(at, VIEW_CORPUS)
    at.session_state["corpus_subtab"] = "Per text"
    at.session_state["ptext_view"] = "Skip / regression rate"
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["data_source_choice"] == "No flags"
    view = at.selectbox(key=editor_key(at, "ptext_view")).value
    assert view == "Skip / regression rate"
    said = [i.value for i in at.info]
    captions = " ".join(c.value for c in at.caption)
    if experimental:
        assert not any("no skip or regression-in flag" in s for s in said)
        assert "Computed from the fixations" in captions
        recipe = json.loads(corpus_tab._recipe_json(*bound[-1]))
        assert recipe["analysis"]["flags"] == "computed from fixations"
    else:
        assert any("no skip or regression-in flag" in s for s in said)
        assert "Computed from the fixations" not in captions
