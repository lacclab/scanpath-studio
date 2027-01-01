"""A word profile needs a common text and observations for its chosen measure."""

from __future__ import annotations

import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio.dataio import data
from tests.conftest import (
    APP_SCRIPT,
    edit_builtin_mapping,
    editor_key,
    pin_data_view,
    pin_view,
)


def _profile_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui import corpus_tab

    corpus_tab.render_per_text_tab(
        corpus_tab.CorpusContext(
            st.session_state["words"], pd.DataFrame(), {}, 700, 460, 14, "Arial"
        )
    )


def _profile(words):
    at = AppTest.from_function(_profile_app)
    at.session_state["words"] = words
    return at.run()


def test_a_trial_number_cannot_combine_unconfirmed_passages():
    words = pd.DataFrame(
        {
            "participant_id": ["a", "b"],
            "trial_id": ["1", "1"],
            "text_id": ["1", "1"],
            "word_id": [1, 1],
            "text": ["Fire", "Snow"],
            "total_fixation_duration_ms": [100, 300],
            data.TEXT_ID_MAPPED: [False, False],
        }
    )
    at = _profile(words)
    assert not at.exception
    assert any("map a **Text ID**" in note.value for note in at.info)
    assert not at.get("plotly_chart")
    at.session_state["words"] = words.assign(**{data.TEXT_ID_MAPPED: [True, False]})
    at.run()
    assert not at.exception
    assert not at.get("plotly_chart")
    at.session_state["words"] = words.iloc[:1]
    at.run()
    assert not at.exception and at.get("plotly_chart")
    # The spelling of the IDs may coincide in a genuine cross-reader text.
    at.session_state["words"] = words.assign(
        **{data.TEXT_ID_MAPPED: True, "text": "Fire"}
    )
    at.run()
    assert not at.exception and at.get("plotly_chart")


def test_an_empty_cohort_profile_explains_the_cause_and_keeps_individual_readings():
    words = pd.DataFrame(
        {
            "participant_id": ["a"],
            "trial_id": ["t"],
            "text_id": ["passage"],
            "word_id": [1],
            "text": ["Word"],
            "first_fixation_duration_ms": pd.array([None], dtype="Float64"),
        }
    )
    at = _profile(words)
    assert not at.exception
    assert not at.get("plotly_chart")
    assert any("No word has a recorded value" in note.value for note in at.info)
    at.session_state["ptext3_readings"] = True
    at.run()
    assert "Open" in at.dataframe[0].value
    assert at.dataframe[0].value["source_value"].isna().all()

    at.session_state["words"] = words.assign(first_fixation_duration_ms=200.0)
    options = next(
        p for p in at.get("popover") if p.proto.popover.label == "Chart settings"
    )
    assert options.selectbox(key=editor_key(at, "ptext_view")).value == "Cohort profile"
    assert {s.key for s in options.selectbox} == {
        editor_key(at, "ptext_view"),
        editor_key(at, "ptext_agg"),
        editor_key(at, "ptext3_spread"),
    }
    assert {s.key for s in at.selectbox} >= {
        editor_key(at, key) for key in ("ptext_text", "ptext_measure")
    }
    at.number_input(key=editor_key(at, "ptext3_min")).set_value(2).run()
    assert not at.exception
    assert not at.get("plotly_chart")
    assert any("Lower it in **Chart settings**" in note.value for note in at.info)
    assert at.dataframe[0].value["source_value"].tolist() == [200.0]
    at.number_input(key=editor_key(at, "ptext3_min")).set_value(1).run()
    assert not at.exception and at.get("plotly_chart")


def test_word_heatmap_keeps_a_word_skipped_by_every_reader():
    at = _profile(
        pd.DataFrame(
            {
                "participant_id": ["a", "a", "a"],
                "trial_id": "one",
                "text_id": "passage",
                "word_id": [9, 10, 12],
                "text": ["between", "the", "lines"],
                "first_fixation_duration_ms": [166, None, 211],
            }
        )
    )
    at.selectbox(key=editor_key(at, "ptext_view")).select(
        "Word × participant heatmap"
    ).run()
    assert not at.exception
    trace = json.loads(at.get("plotly_chart")[0].proto.spec)["data"][0]
    assert trace["type"] == "heatmap"
    assert trace["x"] == [9, 10, 12]


def _group_word_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui import corpus_tab

    render = (
        corpus_tab.render_group_comparison_tab
        if st.session_state["comparison"]
        else corpus_tab.render_per_group_tab
    )
    render(
        corpus_tab.CorpusContext(
            st.session_state["words"], pd.DataFrame(), {}, 700, 460, 14, "Arial"
        )
    )


@pytest.mark.parametrize(
    ("view", "download"),
    [
        ("Word profile", "dl_pgrp15"),
        ("Difference word profile", "dl_cmp19"),
        ("Two-group word heatmap", "dl_cmp22"),
    ],
)
def test_group_word_views_need_a_common_text_only_among_the_selected_readings(
    view, download
):
    words = pd.DataFrame(
        {
            "participant_id": ["a", "b", "c", "d"],
            "trial_id": ["1", "1", "1", "2"],
            "text_id": ["1", "1", "1", "elsewhere"],
            "word_id": [1, 1, 1, 1],
            "text": ["Fire", "Snow", "Wind", "Ice"],
            "total_fixation_duration_ms": [100, 300, 400, 600],
            data.TEXT_ID_MAPPED: [False, True, False, True],
        }
    )
    comparison = view != "Word profile"
    prefix = "cmp" if comparison else "pgrp"
    at = AppTest.from_function(_group_word_app)
    at.session_state["comparison"] = comparison
    at.session_state["words"] = words
    at.session_state[f"{prefix}_view"] = view
    at.session_state[f"{prefix}_mode"] = "Independent filter sets"
    if comparison:
        at.session_state["cmp_setA_participant_id"] = ["a"]
        at.session_state["cmp_setB_participant_id"] = ["b"]
    else:
        at.session_state["pgrp_set0_participant_id"] = ["a", "b"]
    at.run()
    assert not at.exception
    assert any("map a **Text ID**" in note.value for note in at.info)
    assert not at.get("plotly_chart")
    assert download not in {button.key for button in at.download_button}

    # An unrelated third reader's unmapped trial 1 cannot disqualify a and b.
    at.session_state["words"] = words.assign(
        **{data.TEXT_ID_MAPPED: [True, True, False, True]},
        text=["Snow", "Snow", "Wind", "Ice"],
    )
    at.run()
    assert not at.exception and at.get("plotly_chart")
    assert at.selectbox(key=editor_key(at, f"{prefix}_text")).options == [
        "1  (2 participants)"
    ]
    assert download in {button.key for button in at.download_button}

    # One fallback reading is unambiguous, even if both groups include it.
    at.session_state["words"] = words
    key = "cmp_setB_participant_id" if comparison else "pgrp_set0_participant_id"
    at.multiselect(key=editor_key(at, key)).set_value(["a"]).run()
    assert not at.exception and at.get("plotly_chart")
    assert at.selectbox(key=editor_key(at, f"{prefix}_text")).options == [
        "1  (1 participant)"
    ]


def test_missing_demo_measures_can_be_remapped_from_corpus_analysis():
    from tests.test_apptest import _make_apptest

    at = _make_apptest()
    edit_builtin_mapping(
        at, {f"col_map_words_{key}": None for key in data.READING_MEASURE_KEYS}
    )
    pin_view(at, "Corpus Analysis")
    at.run(timeout=90)
    assert not at.exception
    assert all("can't be remapped" not in note.value for note in at.info)
    at.button(key="corpus_map_measures").click().run(timeout=90)
    pin_data_view(at)
    at.run(timeout=90)
    assert not at.exception
    at.selectbox(key=editor_key(at, "col_map_words_measure_tfd")).select(
        "IA_DWELL_TIME"
    ).run(timeout=90)
    at.button(key="builtin_mapping_save").click().run(timeout=90)
    pin_view(at, "Corpus Analysis")
    at.run(timeout=90)
    assert not at.exception
    assert at.selectbox(key=editor_key(at, "corpus_measure")).value == "tfd"


def test_meco_participant_charts_follow_the_available_fixations(monkeypatch):
    from scanpath_studio.dataio import meco
    from tests.test_meco import _report

    monkeypatch.delenv("SCANPATH_EXPERIMENTAL", raising=False)
    report = pd.concat([_report("en", "en_1"), _report("en", "en_2").iloc[:1]])
    words, fixations = meco.normalize_meco(
        pd.DataFrame(), meco._meco_fixations(report), names="canonical"
    )
    # An unrelated source flag says nothing about incoming saccade distances.
    fixations["is_regression"] = False
    name = "MECO report"
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["_datasets"] = {
        name: {"words": words, "fixations": fixations, "raw_gaze": pd.DataFrame()}
    }
    at.session_state["data_source_choice"] = name
    pin_view(at, "Corpus Analysis")
    at.run()

    def chart():
        assert not at.exception
        return json.loads(at.get("plotly_chart")[0].proto.spec)

    assert "en_1" in chart()["layout"]["title"]["text"]
    assert at.selectbox(key=editor_key(at, "prdr_view")).options == [
        "Fixation duration over time",
        "Saccade vs fixation duration",
    ]
    at.selectbox(key=editor_key(at, "prdr_view")).select(
        "Saccade vs fixation duration"
    ).run()
    assert chart()["data"][0]["type"] == "histogram2d"

    at.selectbox(key=editor_key(at, "prdr_pid")).select("en_2").run()
    assert "en_2" in chart()["layout"]["title"]["text"]
    assert at.selectbox(key=editor_key(at, "prdr_view")).options == [
        "Fixation duration over time"
    ]
    assert at.button(key="corpus_map_measures").label == "Add a Words table"


def test_a_fixations_only_upload_can_open_its_words_table_uploader(
    normalized_fixations_df,
):
    name = "Fixations only"
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["_datasets"] = {
        name: {
            "words": data.empty_words_frame(),
            "fixations": normalized_fixations_df,
            "raw_gaze": pd.DataFrame(),
        }
    }
    at.session_state["data_source_choice"] = name
    pin_view(at, "Corpus Analysis")
    at.run()
    assert not at.exception
    button = at.button(key="corpus_map_measures")
    assert button.label == "Add a Words table"
    button.click().run()
    pin_data_view(at)
    at.run()
    assert not at.exception
    assert at.file_uploader(key=f"remap_add_upload_{name}_words")


def test_filtering_out_existing_words_offers_mapping_for_the_dataset(
    normalized_words_df, normalized_fixations_df
):
    name = "Different readers"
    words = normalized_words_df.drop(
        columns=list(data.READING_MEASURE_COLUMNS), errors="ignore"
    )
    words = words.assign(participant_id="word-reader")
    fixations = normalized_fixations_df.assign(participant_id="fixation-reader")
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at.session_state["_datasets"] = {
        name: {"words": words, "fixations": fixations, "raw_gaze": pd.DataFrame()}
    }
    at.session_state["data_source_choice"] = name
    pin_view(at, "Corpus Analysis")
    at.run()
    assert not at.exception
    at.session_state["corpus_pool_popover"] = True
    at.run()
    at.multiselect(key=editor_key(at, "filter_participants")).set_value(
        ["fixation-reader"]
    ).run()
    assert not at.exception
    assert at.button(key="corpus_map_measures").label == "Map reading measures"


def _answer_screens():
    """One text, two screens; on each, word 1 is one word for two readers and
    another for the third — the third reader differs between the screens."""
    rows = []
    for screen, odd in (("s1", "p3"), ("s2", "p1")):
        for reader in ("p1", "p2", "p3"):
            word = "no" if reader == odd else "yes"
            rows += [
                [reader, "t", "story", screen, 1, word, 100.0],
                [reader, "t", "story", screen, 2, "the", 50.0],
            ]
    return pd.DataFrame(
        rows,
        columns=[
            "participant_id",
            "trial_id",
            "text_id",
            "screen_id",
            "word_id",
            "text",
            "total_fixation_duration_ms",
        ],
    )


def _version_picker(at):
    return next((s for s in at.selectbox if s.label == "Word version"), None)


@pytest.mark.parametrize("profile", ["text", "group"])
def test_an_omitted_word_alone_offers_a_version_choice(profile):
    words = _answer_screens().drop(index=5)
    words["text"] = words["text"].replace("no", "yes")
    if profile == "text":
        at = _profile(words)
    else:
        at = AppTest.from_function(_group_word_app)
        at.session_state["comparison"] = False
        at.session_state["words"] = words
        at.session_state["pgrp_view"] = "Word profile"
        at.session_state["pgrp_mode"] = "Independent filter sets"
        at.run()
    assert not at.exception
    picker = _version_picker(at)
    assert picker is not None
    assert [opt.split(" · ")[1] for opt in picker.options] == [
        "2 reading(s)",
        "1 reading(s)",
    ]
    picker.select_index(1).run()
    assert not at.exception
    assert _version_picker(at).index == 1


def test_a_word_version_is_chosen_per_screen():
    at = _profile(_answer_screens())
    picker = _version_picker(at)
    assert picker is not None
    assert picker.value is None
    assert [o.split(" · ")[1] for o in picker.options] == [
        "2 reading(s)",
        "1 reading(s)",
    ]
    picker.select_index(1).run()
    assert not at.exception
    assert _version_picker(at).index == 1
    # Another screen's versions are other readers: the choice does not follow.
    next(s for s in at.selectbox if s.label == "Screen").select("s2").run()
    assert not at.exception
    assert _version_picker(at).value is None
