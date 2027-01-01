"""The whole-corpus comparison, its drill-downs and the published result."""

from __future__ import annotations

import functools
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import api, cli
from scanpath_studio.analysis import aggregation as agg
from scanpath_studio.dataio import data
from scanpath_studio.ui import corpus_tab
from tests.conftest import APP_SCRIPT, editor_key, pin_view


def test_overview_weights_readings_then_participants_and_retains_empty_groups():
    words = pd.DataFrame(
        {
            "text_id": ["X", "X", "X", "X", "X", "X", "Y"],
            "participant_id": ["a", "a", "a", "b", "b", "c", "c"],
            "trial_id": [1, 1, 2, 1, 1, 1, 2],
            "screen_id": ["one", "two", "one", "one", "one", "one", "one"],
            "total_fixation_duration_ms": [0, 20, 100, 200, np.inf, -np.inf, np.nan],
        }
    )
    texts = agg.corpus_overview(words, agg.MEASURES["tfd"], "text").set_index("text_id")
    # A's reading means are 10 and 100. A and B contribute 55 and 200 to X.
    assert texts.loc["X"].to_dict() == {
        "value": 127.5,
        "lo": 55,
        "hi": 200,
        "n_readings": 3,
        "n_participants": 2,
        "n_values": 4,
        "n_word_rows": 6,
    }
    assert texts.loc["Y", ["value", "lo", "hi"]].isna().all()
    assert texts.loc["Y", ["n_participants", "n_values", "n_word_rows"]].tolist() == [
        0,
        0,
        1,
    ]
    readers = agg.corpus_overview(words, agg.MEASURES["tfd"], "participant").set_index(
        "participant_id"
    )
    assert readers.loc["a", ["value", "lo", "hi", "n_readings"]].tolist() == [
        55,
        10,
        100,
        2,
    ]
    assert np.isnan(readers.loc["c", "value"])
    by_text = agg.corpus_overview(
        words, agg.MEASURES["tfd"], "text", spread="SD"
    ).set_index("text_id")
    assert by_text["value"].equals(texts["value"])
    assert by_text.loc["X", "sd"] == pytest.approx(np.std([55, 200], ddof=1))
    assert np.isnan(by_text.loc["Y", "sd"])
    by_reader = agg.corpus_overview(
        words, agg.MEASURES["tfd"], "participant", spread="SD"
    ).set_index("participant_id")
    assert by_reader.loc["a", "sd"] == pytest.approx(np.std([10, 100], ddof=1))
    assert np.isnan(by_reader.loc["b", "sd"])


def test_figure_one_bars_span_one_sample_sd_of_six_reader_means():
    folder = Path(__file__).resolve().parents[1] / "paper" / "figure1" / "texts"
    recipe = folder / "recipes" / "by_text.json"
    words, fixations = api.load_scanpath_data(
        folder / "words.csv", folder / "fixations.csv"
    )
    table = api.run_analysis_recipe(recipe, words, fixations)
    trace = api.plot_analysis_recipe(recipe, table).data[0]

    # Both panels use the passage, without the comprehension question.
    assert set(words["screen_id"]) == set(fixations["screen_id"]) == {"passage"}
    readers = (
        pd.read_csv(folder / "words.csv")
        .groupby(["text_id", "participant_id"])["total_fixation_duration_ms"]
        .mean()
        .unstack()
    )
    assert readers.shape == (4, 6)
    assert readers.notna().all().all()
    assert [row[0] for row in trace.customdata] == readers.index.tolist()
    np.testing.assert_allclose(trace.x, readers.mean(axis=1))
    sd = readers.std(axis=1, ddof=1)
    np.testing.assert_allclose(trace.error_x.array, sd)
    np.testing.assert_allclose(trace.error_x.arrayminus, sd)


def _overview_app():
    import streamlit as st

    from scanpath_studio.ui.corpus_overview import render_corpus_overview

    render_corpus_overview(
        st.session_state["words"],
        group_by="participant",
        profile_host=st.container(),
        measure_host=st.container(),
        download=lambda *args, **kwargs: None,
        canvas_width=700,
        base_font_size=14,
        font_family="Arial",
        colors=("#0072B2", "#D55E00"),
    )


def test_unmapped_trial_numbers_and_nullable_empty_readings():
    measure = agg.MEASURES["tfd"]
    words = pd.DataFrame(
        {
            "participant_id": ["a", "b"],
            "trial_id": ["1", "1"],
            "text_id": ["1", "1"],
            data.TEXT_ID_MAPPED: [False, False],
            measure.column: pd.array([320, None], dtype="Float64"),
        }
    )
    with pytest.raises(ValueError, match="mapped Text ID"):
        agg.corpus_overview(words, measure, "text")
    at = AppTest.from_function(_overview_app)
    at.session_state["words"] = words
    at.run()
    assert not at.exception
    assert at.selectbox(key=editor_key(at, "corpus_inspect_participant")).value is None
    assert at.button(key="corpus_open_profile").label == "Open participant profile"
    at.selectbox(key=editor_key(at, "corpus_inspect_participant")).select("b").run()
    assert not at.exception
    assert any("no recorded values for this measure" in c.value for c in at.caption)
    at.session_state["words"] = words.iloc[1:]
    at.run()
    assert not at.exception
    assert any("change the trial filters" in note.value for note in at.info)
    # A mapped Text ID can legitimately equal a trial ID. Only that reader
    # belongs to text 1, even though the generated ID has the same spelling.
    mixed = words.assign(**{data.TEXT_ID_MAPPED: [True, False]})
    text = agg.corpus_overview(mixed, measure, "text").iloc[0]
    assert text["text_id"] == "1" and text["n_word_rows"] == 1


def test_shared_measure_flags_are_cached_by_frame_and_measure(monkeypatch):
    from scanpath_studio.ui import corpus_overview as overview

    original = overview.shared_word_values
    calls = []

    def counted(words, measure):
        calls.append(measure.key)
        return original(words, measure)

    monkeypatch.setattr(overview, "shared_word_values", counted)
    overview._shared_flags.clear()

    def flags(words, measure):
        return overview._shared_flags(words, data.frame_fingerprint(words), measure)

    words = pd.DataFrame(
        {
            data.AOI_TRIAL_ID: ["page", "page"],
            "first_pass_skip_flag_source": ["computed", "imported"],
        }
    )
    assert flags(words, "tfd") == (True, True)
    assert flags(words.copy(), "tfd") == (True, True)
    assert flags(words, "skip") == (False, True)
    assert flags(words.assign(first_pass_skip_flag_source="computed"), "skip") == (
        False,
        False,
    )
    assert calls == ["tfd", "skip", "skip"]


def test_shared_stimulus_values_do_not_enter_reading_summaries():
    measure = agg.MEASURES["tfd"]
    stimulus = pd.DataFrame(
        {
            "participant_id": [data.STIMULUS_PARTICIPANT],
            "trial_id": ["t"],
            "text_id": ["passage"],
            data.STIMULUS_WORDS_FLAG: [True],
            measure.column: [320],
        }
    )
    readings = pd.DataFrame(
        {
            "participant_id": ["a", "b"],
            "trial_id": ["t", "t"],
            "text_id": ["passage"] * 2,
        }
    )
    copies = data.broadcast_stimulus_words(stimulus, readings)
    assert len(copies) == 2
    for group in ("participant", "text"):
        assert agg.corpus_overview(copies, measure, group).empty
    at = AppTest.from_function(_overview_app)
    at.session_state["words"] = copies
    at.run()
    assert not at.exception
    assert "shared across readings" in at.info[0].value
    assert not at.metric
    own = readings.iloc[:1].assign(**{measure.column: 200})
    out = agg.corpus_overview(pd.concat([copies, own]), measure, "text").iloc[0]
    assert out[["value", "n_participants", "n_word_rows"]].tolist() == [200, 1, 1]


def test_shared_word_values_tint_boxes_without_becoming_reading_observations():
    from scanpath_studio.analysis import measures

    stimulus = pd.DataFrame(
        {
            "participant_id": [data.STIMULUS_PARTICIPANT],
            "trial_id": "t",
            "text_id": "story",
            "word_id": 1,
            "text": "the",
            "x": 10,
            "y": 50,
            "height": 10,
            "width": 32,
            data.STIMULUS_WORDS_FLAG: True,
            "total_fixation_duration_ms": 100,
            "first_pass_skip_flag": False,
            "trial_index": 1,
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p", "q"],
            "trial_id": "t",
            "text_id": "story",
            "word_id": 1,
            "x": 20,
            "y": 55,
            "duration_ms": [20, 30],
            "timestamp_ms": 0,
        }
    )
    copies = data.broadcast_stimulus_words(stimulus, fixations)
    measure = agg.MEASURES["tfd"]
    args = copies, "text_id", "story", measure
    profile = agg.cohort_word_profile(*args).iloc[0]
    assert profile["n"] == 0 and pd.isna(profile["value"])
    assert agg.reading_word_contributions(*args).empty
    assert agg.word_rate_profile(copies, "text_id", "story").iloc[0]["n_skip"] == 0
    assert agg.reader_means(copies, measure).size == 0
    assert agg.metric_by_trial_index(copies, measure.column).empty
    assert agg.word_box_aggregate(*args, agg="sum").iloc[0]["value"] == 100
    # Reader-specific calculations on the same shared layout remain eligible.
    calculated = measures.compute_per_word_measures(
        fixations, copies.drop(columns=measure.column)
    )
    actual = agg.cohort_word_profile(calculated, "text_id", "story", measure).iloc[0]
    assert (actual["value"], actual["n"]) == (25, 2)
    overview = agg.corpus_overview(calculated, measure, "text").iloc[0]
    assert (overview["value"], overview["n_participants"]) == (25, 2)


def _assert_overview_recipe_replays(captured, tmp_path, group, spread):
    """Assert the saved Overview recipe replays to the app's CSV via the API and CLI."""
    saved = tmp_path / "overview.recipe.json"
    saved.write_text(captured["recipe"]())
    recipe = json.loads(saved.read_bytes())
    assert recipe["analysis"]["group_by"] == group.lower()
    assert recipe["figure"].get("overview_spread", "range") == spread.lower()
    assert recipe["selection"]["participants"] == ["l7_183"]
    expected = captured["csv"]()
    assert (
        api.run_analysis_recipe(saved, *api.load_sample_data())
        .to_csv(index=False)
        .encode()
        == expected
    )
    out = tmp_path / "overview.csv"
    cli.main(["recipe", str(saved), "--sample", "-o", str(out)])
    assert out.read_bytes() == expected
    fig = api.plot_analysis_recipe(saved, out)
    summary = pd.read_csv(out)
    if spread == "SD":
        np.testing.assert_allclose(fig.data[0].error_x.array, summary["sd"])
        np.testing.assert_allclose(fig.data[0].error_x.arrayminus, summary["sd"])
    elif spread == "None":
        assert fig.data[0].error_x.array is None
        assert not {"lo", "hi", "sd"} & set(summary)
    else:
        assert {"lo", "hi"} <= set(summary)
    recipe["analysis"]["aggregation"] = "median"
    with pytest.raises(ValueError, match="supports the mean"):
        api.run_analysis_recipe(recipe, *api.load_sample_data())


@pytest.mark.parametrize("group", ["Text", "Participant"])
@pytest.mark.parametrize("spread", ["Range", "SD", "None"])
def test_filtered_overview_replays_and_opens_selected_profile(
    group, spread, tmp_path, monkeypatch
):
    captured = {}

    def capture(func, *args, **kwargs):
        callback = functools.partial(func, *args, **kwargs)
        if func is corpus_tab._recipe_json and args[2].startswith("overview_"):
            captured["recipe"] = callback
        if func is corpus_tab._tidy_csv and "n_word_rows" in args[0]:
            captured["csv"] = callback
        return callback

    monkeypatch.setattr(corpus_tab, "partial", capture)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90).run()
    at.session_state["filter_participants"] = ["l7_183"]
    at.run()
    pin_view(at, "Corpus Analysis")
    at.run()
    at.selectbox(key=editor_key(at, "corpus_measure")).select("ffd")
    at.selectbox(key=editor_key(at, "corpus_spread")).select(spread)
    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        group + "s"
    ).run()
    assert not at.exception
    assert "csv" not in captured and not at.dataframe
    at.session_state["corpus_summary_table"] = True
    at.run()
    assert not at.exception
    assert at.session_state["corpus_subtab"] == "Overview"
    assert at.selectbox(key=editor_key(at, "corpus_measure")).value == "ffd"
    _assert_overview_recipe_replays(captured, tmp_path, group, spread)
    selector = at.selectbox(key=editor_key(at, f"corpus_inspect_{group.lower()}"))
    selected = selector.options[-1]
    selector.select(selected).run()
    with monkeypatch.context() as profile:
        if group == "Participant":

            def unused_enrichment(*args, **kwargs):
                pytest.fail(
                    "Word distributions should read only the supplied word values."
                )

            profile.setattr(corpus_tab, "_c_enrich_fix", unused_enrichment)
        at.button(key="corpus_open_profile").click().run()
    assert not at.exception
    if group == "Text":
        assert at.selectbox(key=editor_key(at, "ptext_text")).value.startswith(
            f"{selected}  ("
        )
        assert at.selectbox(key=editor_key(at, "ptext_view")).value == "Cohort profile"
        assert (
            at.selectbox(key=editor_key(at, "ptext_measure")).value
            == agg.MEASURES["ffd"].label
        )
        view_key, alternate = "ptext_view", "Measure on the stimulus"
    else:
        assert at.selectbox(key=editor_key(at, "prdr_pid")).value == selected
        assert (
            at.selectbox(key=editor_key(at, "prdr_measure")).value
            == agg.MEASURES["ffd"].label
        )
        view_key, alternate = "prdr_view", "Per-trial trend"
    # The first edit inside Chart settings must replace the drill-down default.
    at.selectbox(key=editor_key(at, view_key)).select(alternate).run()
    assert at.selectbox(key=editor_key(at, view_key)).value == alternate


def test_bookmarked_overview_opens_group_comparison_with_the_same_measure():
    from streamlit.util import calc_hash

    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at._page_hash = calc_hash("corpus-analysis")
    at.query_params.update(
        {"corpus_group_by": "Participant", "corpus_measure": agg.MEASURES["ffd"].label}
    )
    at.run()
    assert at.selectbox(key=editor_key(at, "corpus_measure")).value == "ffd"
    assert (
        at.segmented_control(key=editor_key(at, "corpus_destination")).value
        == "Participants"
    )
    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        "Groups"
    ).run()
    assert not at.exception
    assert at.toggle(key=editor_key(at, "groups_compare")).value
    assert (
        at.selectbox(key=editor_key(at, "cmp_view")).value == "Group means & difference"
    )
    assert (
        at.selectbox(key=editor_key(at, "cmp_measure")).value
        == agg.MEASURES["ffd"].label
    )


def test_overview_figure_limits_only_the_chart_and_keeps_csv_identifiers(
    tmp_path, monkeypatch
):
    ids = ["001", "01", "NA", *map(str, range(11))]
    values = np.arange(len(ids), 0, -1)
    table = pd.DataFrame(
        {"Reader": ids, "value": values, "lo": values - 1, "hi": values + 2}
    )
    csv = tmp_path / "summary.csv"
    table.to_csv(csv, index=False)
    figures = []
    monkeypatch.setattr(
        api, "save_figure", lambda figure, path: figures.append(figure) or path
    )
    cli.main(
        [
            "corpus",
            "--input",
            str(csv),
            "--kind",
            "overview",
            "--series-col",
            "Reader",
            "-o",
            str(tmp_path / "figure.html"),
        ]
    )
    for fig in (
        figures[0],
        api.plot_corpus_figure(table, kind="overview", series_col="Reader"),
    ):
        assert list(fig.layout.yaxis.ticktext) == ids[:12]
        assert list(fig.data[0].error_x.array) == [2] * 12
        assert list(fig.data[0].error_x.arrayminus) == [1] * 12
        assert "12 of 14" in fig.layout.title.text


def test_sd_chart_preserves_full_bars_for_rates_and_singletons(tmp_path, monkeypatch):
    table = pd.DataFrame(
        {"series": ["A", "B"], "value": [0.5, 0.2], "sd": [np.sqrt(0.5), np.nan]}
    )
    csv = tmp_path / "summary.csv"
    table.to_csv(csv, index=False)
    figures = []
    monkeypatch.setattr(
        api, "save_figure", lambda figure, path: figures.append(figure) or path
    )
    cli.main(
        [
            "corpus",
            "--input",
            str(csv),
            "--kind",
            "overview",
            "--overview-spread",
            "sd",
            "--percent",
            "-o",
            str(tmp_path / "figure.html"),
        ]
    )
    trace = figures[0].data[0]
    np.testing.assert_allclose(trace.error_x.array, table["sd"])
    np.testing.assert_allclose(trace.error_x.arrayminus, table["sd"])
    assert trace.customdata[0][1] == "SD 70.7%"
    assert trace.customdata[1][1] == "SD unavailable"


@pytest.mark.parametrize("sd", [-1, np.inf])
def test_overview_rejects_invalid_standard_deviations(sd):
    table = pd.DataFrame({"series": ["A"], "value": [2], "sd": [sd]})
    with pytest.raises(ValueError, match="nonnegative"):
        api.plot_corpus_figure(table, kind="overview", overview_spread="sd")


def test_chart_preserves_large_numeric_ids_in_hover_labels():
    ids = [2**60, 2**60 + 1]
    table = pd.DataFrame(
        {"series": ids, "value": [3.5, 2.5], "lo": [3, 2], "hi": [4, 3]}
    )
    fig = api.plot_corpus_figure(table, kind="overview")
    assert [p[0] for p in fig.data[0].customdata] == list(map(str, ids))


def test_inspecting_a_lower_rank_moves_the_chart_to_that_participant():
    at = AppTest.from_function(_overview_app)
    ids = [f"reader-{n:02d}" for n in range(15)]
    at.session_state["words"] = pd.DataFrame(
        {
            "participant_id": ids,
            "trial_id": ["one"] * len(ids),
            "total_fixation_duration_ms": list(range(15, 0, -1)),
        }
    )
    at.run()
    at.selectbox(key=editor_key(at, "corpus_inspect_participant")).select(ids[-2]).run()
    assert not at.exception
    fig = json.loads(at.get("plotly_chart")[0].proto.spec)
    assert fig["layout"]["yaxis"]["ticktext"] == ids[12:]
    assert fig["data"][0]["marker"]["symbol"] == ["circle", "diamond", "circle"]
    assert any("ranks 13–15 of 15" in c.value for c in at.caption)
    # The participant mean weights readings, not words.
    assert any(
        "each reading counting equally" in c.value
        and "range across readings" in c.value
        for c in at.caption
    )


def test_rate_chart_and_table_display_the_underlying_proportions_as_percentages(
    tmp_path, monkeypatch
):
    at = AppTest.from_function(_overview_app)
    at.session_state["words"] = pd.DataFrame(
        {
            "participant_id": ["a", "a", "b"],
            "trial_id": ["t"] * 3,
            "first_pass_skip_flag": [True, False, False],
        }
    )
    at.session_state["corpus_summary_table"] = True
    at.run()
    assert not at.exception
    assert at.selectbox(key=editor_key(at, "corpus_inspect_participant")).value is None
    at.selectbox(key=editor_key(at, "corpus_inspect_participant")).select("a").run()
    assert any("**50.0%** mean" in m.value for m in at.markdown)
    assert at.dataframe[0].value["value"].tolist() == [0.5, 0.0]
    assert (
        json.loads(at.dataframe[0].proto.columns)["value"]["type_config"]["format"]
        == "percent"
    )
    fig = json.loads(at.get("plotly_chart")[0].proto.spec)
    csv = tmp_path / "skip.csv"
    at.dataframe[0].value.to_csv(csv, index=False)
    figures = []
    monkeypatch.setattr(
        api, "save_figure", lambda fig, path: figures.append(fig) or path
    )
    cli.main(
        [
            "corpus",
            "--input",
            str(csv),
            "--kind",
            "overview",
            "--series-col",
            "participant_id",
            "--percent",
            "-o",
            str(tmp_path / "skip.html"),
        ]
    )
    for output in (fig, figures[0].to_plotly_json()):
        assert output["layout"]["xaxis"]["tickformat"].endswith("%")
        assert "%{x:.1%}" in output["data"][0]["hovertemplate"]


def _participant_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.corpus_tab import CorpusContext, render_per_reader_tab

    render_per_reader_tab(
        CorpusContext(
            st.session_state["words"], pd.DataFrame(), {}, 700, 460, 14, "Arial"
        )
    )


def test_participant_profile_explains_missing_comparisons_and_counts_binary_words():
    at = AppTest.from_function(_participant_app)
    at.session_state["words"] = pd.DataFrame(
        {
            "participant_id": ["a", "a", "b"],
            "trial_id": ["t"] * 3,
            "first_pass_skip_flag": [True, False, pd.NA],
            "first_fixation_duration_ms": [np.nan, np.nan, 200],
        }
    )
    at.run()
    assert not at.exception
    assert any("Participant a has no recorded values" in s.value for s in at.info)
    fig = json.loads(at.get("plotly_chart")[0].proto.spec)
    assert [trace["name"] for trace in fig["data"]] == ["Other participants"]
    assert fig["data"][0]["spanmode"] == "hard"
    at.selectbox(key=editor_key(at, "prdr_measure")).select(
        agg.MEASURES["skip"].label
    ).run()
    assert not at.exception
    assert any("No other participant has a value" in s.value for s in at.info)
    assert [(m.label, m.value) for m in at.metric] == [("Participant a", "50.0%")]
    assert any("1 of 2 word observations" in c.value for c in at.caption)
    assert not at.get("plotly_chart")


def test_excluding_trial_fallbacks_preserves_distinct_large_numeric_text_ids():
    measure = agg.MEASURES["tfd"]
    ids = [2**60, 2**60 + 1, 2**60 + 2]
    words = pd.DataFrame(
        {
            "text_id": ids,
            "participant_id": ["a", "b", "c"],
            "trial_id": [1, 1, 1],
            data.TEXT_ID_MAPPED: [True, True, False],
            measure.column: [100, 200, 300],
        }
    )
    table = agg.corpus_overview(words, measure, "text")
    assert table["text_id"].tolist() == [ids[1], ids[0]]
    assert table["value"].tolist() == [200, 100]


@pytest.mark.parametrize(
    ("value", "lo", "hi", "message"),
    [
        (2.0, np.nan, 4.0, "needs a finite mean"),
        (2, 3, 4, "must fall between"),
        (np.inf, 0, 3, "needs a finite mean"),
        (1, 0, "bad", "Unable to parse string"),
    ],
)
def test_overview_rejects_invalid_ranges(value, lo, hi, message):
    table = pd.DataFrame({"series": ["p1"], "value": [value], "lo": [lo], "hi": [hi]})
    with pytest.raises(ValueError, match=message):
        api.plot_corpus_figure(table, kind="overview")


def test_percent_overview_requires_proportions():
    counts = pd.DataFrame({"series": ["p1"], "value": [40], "lo": [15], "hi": [60]})
    with pytest.raises(ValueError, match="proportions from 0 to 1"):
        api.plot_corpus_figure(counts, kind="overview", as_percent=True)


def test_compare_groups_shows_rate_changes_in_percentage_points():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    pin_view(at, "Corpus Analysis")
    at.session_state["corpus_measure"] = "skip"
    at.run()
    at.segmented_control(key=editor_key(at, "corpus_destination")).set_value(
        "Groups"
    ).run()
    assert not at.exception
    means = [m.value for m in at.metric if m.label.endswith(" mean")]
    assert len(means) == 2 and all(v.endswith("%") for v in means)
    a, b = (float(v.removesuffix("%")) for v in means)
    diff = next(m for m in at.metric if "percentage points" in m.label)
    assert float(diff.value.replace("−", "-")) == pytest.approx(a - b, abs=0.15)


def test_deselection_after_leaving_the_chart_keeps_the_inspected_text(monkeypatch):
    from scanpath_studio.ui import corpus_overview

    state = {"corpus_inspect_text": "passage"}
    monkeypatch.setattr(corpus_overview.st, "session_state", state)
    corpus_overview._inspect_point("unmounted_chart", "text", ["another-passage"], ())
    assert state["corpus_inspect_text"] == "passage"
