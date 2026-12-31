"""The charts of a whole corpus: every text or participant side by side, a bar
per group, and every text's words against a word feature."""

from __future__ import annotations

import functools
import json

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import api, cli
from scanpath_studio.analysis import aggregation as agg
from scanpath_studio.ui import corpus_tab
from tests.conftest import APP_SCRIPT, editor_key, pin_view

_TFD = agg.MEASURES["tfd"]


def _summary(count: int) -> pd.DataFrame:
    values = np.linspace(100, 400, count)
    return pd.DataFrame(
        {"text": [f"t{i:03}" for i in range(count)], "value": values, "sd": 20.0}
    ).sample(frac=1, random_state=1)


def test_a_ranked_chart_draws_every_group_from_lowest_to_highest():
    fig = api.plot_corpus_figure(
        _summary(200),
        kind="ranked",
        series_col="text",
        overview_spread="sd",
        row_label="Texts",
        highlight_rank=1,
    )
    (dots,) = fig.data
    assert [c[0] for c in dots.customdata] == [f"t{i:03}" for i in range(200)]
    assert list(dots.x) == list(range(1, 201))
    np.testing.assert_allclose(dots.y, np.linspace(100, 400, 200))
    assert list(dots.error_y.array) == [20.0] * 200
    # Rank 1 is the highest mean, at the right end.
    assert dots.marker.symbol[-1] == "diamond"
    assert dots.marker.symbol.count("diamond") == 1
    assert fig.layout.xaxis.title.text.startswith("Texts (n = 200)")
    # Two hundred names would run into each other.
    assert fig.layout.xaxis.ticktext is None


def test_a_ranked_chart_of_a_few_groups_names_them():
    fig = api.plot_corpus_figure(
        _summary(3), kind="ranked", series_col="text", overview_spread="sd"
    )
    assert list(fig.layout.xaxis.ticktext) == ["t000", "t001", "t002"]


def test_group_means_draw_a_bar_and_its_error_per_group():
    table = pd.DataFrame(
        {
            "group": ["B", "A", "C"],
            "value": [0.2, 0.1, np.nan],
            "error": [0.05, None, 1],
        }
    )
    fig = api.plot_corpus_figure(
        table,
        kind="means",
        series_col="group",
        spread_label="SEM",
        as_percent=True,
        error_bar_thickness=4,
    )
    (bars,) = fig.data
    # The table's order, without the group that has no mean.
    assert list(bars.x) == ["B", "A"] and list(bars.y) == [0.2, 0.1]
    assert bars.error_y.array[0] == 0.05 and np.isnan(bars.error_y.array[1])
    assert bars.error_y.thickness == 4
    assert list(bars.customdata) == ["<br>\u00b15.0% SEM", "<br>SEM unavailable"]
    with pytest.raises(ValueError, match="zero or more"):
        api.plot_corpus_figure(table.assign(error=-1), kind="means", series_col="group")
    with pytest.raises(ValueError, match="name of its own"):
        api.plot_corpus_figure(
            table.assign(group="A"), kind="means", series_col="group"
        )
    with pytest.raises(ValueError, match="proportions from 0 to 1"):
        api.plot_corpus_figure(
            table.assign(value=45),
            kind="means",
            series_col="group",
            as_percent=True,
        )


def _feature_figure(x, y, **options):
    return api.plot_corpus_figure(
        pd.DataFrame({"feature": x, "value": y}), kind="feature", **options
    )


def test_the_mean_line_is_the_mean_at_each_whole_number_with_enough_words():
    x = [2, 2, 2, 5, 5, 5, 5, 9]
    y = [10, 20, 30, 100, 100, 200, 200, 999]
    dots, line = _feature_figure(x, y, feature_line="mean", feature_jitter=True).data
    assert list(line.x) == [2, 5] and list(line.y) == [20, 150]
    assert list(line.customdata) == [3, 4]
    # Jitter moves the drawn dot; the hover keeps the number.
    assert 0 < np.abs(np.subtract(dots.x, x)).max() <= 0.3
    assert [c[0] for c in dots.customdata] == x and list(dots.y) == y


def test_the_mean_line_steps_a_continuous_feature_evenly():
    x = np.linspace(1.55, 7.7, 5000)
    dots, line = _feature_figure(
        x, 2 * x, feature_line="mean", feature_jitter=True
    ).data
    # Each mean stands at the middle of the words it is about, so the two half
    # steps at the ends lie inside the data too.
    np.testing.assert_allclose(np.diff(line.x)[1:-1], 0.5, atol=0.01)
    np.testing.assert_allclose(line.y, 2 * np.asarray(line.x))
    assert min(x) < line.x[0] and line.x[-1] < max(x)
    # No whole numbers to spread around.
    np.testing.assert_array_equal(dots.x, x)


@pytest.mark.parametrize("line", ["trend", "mean"])
def test_a_line_is_drawn_the_way_its_dots_are(line):
    """Plotly puts canvas dots over an SVG line, whatever the order."""
    for size, drawn_as in ((50, "scatter"), (6000, "scattergl")):
        x = np.linspace(1, 9, size)
        fig = _feature_figure(x, x, feature_line=line)
        assert [t.type for t in fig.data] == [drawn_as] * 2


@pytest.mark.parametrize("line", ["trend", "mean", "none"])
def test_a_feature_with_one_value_or_none_draws(line):
    for x, y in (([3.5] * 4, [1, 2, 3, 4]), ([None], [None])):
        assert _feature_figure(x, y, feature_line=line).data[0].name == "words"
    with pytest.raises(ValueError, match="feature_line must be one of"):
        _feature_figure([1], [1], feature_line="spline")


def test_all_texts_read_the_words_most_readers_of_each_text_saw():
    """One reader's word 1 is another word: their reading is left out, not
    averaged into the word the others read."""
    rows = [
        ("t", reader, word_id, text, value)
        for reader, second, value in (
            ("a", "bb", 100),
            ("b", "bb", 200),
            ("c", "x", 900),
        )
        for word_id, text in ((0, "aaa"), (1, second))
    ]
    rows += [("u", "c", 0, "cccc", 50)]
    words = pd.DataFrame(
        rows,
        columns=[
            "text_id",
            "participant_id",
            "word_id",
            "text",
            "total_fixation_duration_ms",
        ],
    ).assign(trial_id=lambda t: t["text_id"])
    out = agg.pooled_word_measure_vs_feature(words, "text_id", _TFD, "word_letters")
    assert out.to_dict("list") == {
        "text_id": ["t", "t", "u"],
        "word_id": [0, 1, 0],
        "value": [150.0, 150.0, 50.0],
        "feature": [3.0, 2.0, 4.0],
        "word_text": ["aaa", "bb", "cccc"],
    }
    assert out.attrs["readings_left_out"] == 1
    # Rows that name no text are no text's other word version.
    unnamed = words.assign(text_id=None, trial_id=[*"12345", "6", "7"])
    more = pd.concat([words, unnamed], ignore_index=True)
    again = agg.pooled_word_measure_vs_feature(more, "text_id", _TFD, "word_letters")
    pd.testing.assert_frame_equal(again, out, check_dtype=False)
    assert again.attrs == out.attrs


def _open(monkeypatch, prefix, columns, **state):
    """The page with ``state``, and the recipe and CSV its table downloads."""
    captured = {}

    def capture(func, *args, **kwargs):
        callback = functools.partial(func, *args, **kwargs)
        if func is corpus_tab._recipe_json and args[2].startswith(prefix):
            captured["recipe"] = callback
        elif func is corpus_tab._tidy_csv and columns <= set(args[0]):
            captured["csv"] = callback
        return callback

    monkeypatch.setattr(corpus_tab, "partial", capture)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90).run()
    pin_view(at, "Corpus Analysis")
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at, captured


def _replayed(captured, tmp_path):
    """The recipe's figure entry, and the figure both replays draw."""
    saved = tmp_path / "saved.recipe.json"
    saved.write_text(captured["recipe"](), encoding="utf-8")
    expected = captured["csv"]()
    table = api.run_analysis_recipe(saved, *api.load_sample_data())
    assert table.to_csv(index=False).encode() == expected
    out, drawn = tmp_path / "t.csv", tmp_path / "t.html"
    cli.main(["recipe", str(saved), "--sample", "-o", str(out), "--figure", str(drawn)])
    assert out.read_bytes() == expected and drawn.stat().st_size
    return json.loads(saved.read_bytes()), api.plot_analysis_recipe(saved, table)


@pytest.mark.parametrize("group", ["Text", "Participant"])
def test_the_whole_ranking_keeps_its_link_and_replays(group, monkeypatch, tmp_path):
    at, captured = _open(
        monkeypatch,
        "overview_",
        {"n_word_rows"},
        corpus_group_by=group,
        corpus_show="All",
        corpus_summary_table=True,
    )
    assert at.query_params["corpus_show"] == "All"
    recipe, fig = _replayed(captured, tmp_path)
    assert recipe["figure"]["kind"] == "ranked"
    assert recipe["figure"]["row_label"] == f"{group}s"
    assert len(fig.data[0].x) == recipe["result"]["rows"]
    assert np.all(np.diff(fig.data[0].y) >= 0)
    at.selectbox(key=editor_key(at, "corpus_show")).select("List").run()
    assert not at.exception and "corpus_show" not in at.query_params


def test_a_click_on_the_whole_ranking_picks_the_dot_clicked(monkeypatch):
    from scanpath_studio.ui import corpus_overview

    measured = _summary(20).sort_values("value", ascending=False)
    monkeypatch.setattr(
        corpus_overview.st, "session_state", {"corpus_show": "All"}, raising=False
    )
    shown = corpus_overview.shown_groups(
        measured, "text", "t018", group_by="text", name="n"
    )
    fig = api.plot_corpus_figure(
        shown.rows,
        **shown.options,
        highlight_rank=shown.highlight_rank,
        series_col="text",
        overview_spread="sd",
    )
    assert [c[0] for c in fig.data[0].customdata] == shown.ids
    assert shown.ids[fig.data[0].marker.symbol.index("diamond")] == "t018"


def test_a_feature_chart_opens_on_the_words_of_the_picked_text(monkeypatch):
    at, _captured = _open(
        monkeypatch,
        "feature_",
        {"feature", "word_id"},
        corpus_subtab="Per text",
        ptext_view="Measure vs feature",
    )
    assert at.session_state["ptext5_words"] == "This text"


def test_all_texts_against_a_feature_replays(monkeypatch, tmp_path):
    at, captured = _open(
        monkeypatch,
        "feature_",
        {"feature", "word_id"},
        corpus_subtab="Per text",
        ptext_view="Measure vs feature",
        ptext5_feat="Word length (letters)",
        ptext5_words="All texts",
        ptext5_screen="Paragraph",
        ptext5_line="mean",
        ptext5_jitter=True,
    )
    assert any("Each dot is one word in one text" in c.value for c in at.caption)
    recipe, fig = _replayed(captured, tmp_path)
    assert recipe["analysis"]["text"]["all"] is True
    assert recipe["analysis"]["screen"] == "Paragraph"
    assert recipe["figure"]["feature_line"] == "mean"
    assert recipe["figure"]["feature_jitter"] is True
    assert [t.name for t in fig.data] == ["words", "mean"]
    # Clearing the choice returns to the text picked above.
    at.session_state["ptext5_words"] = "This text"
    at.run()
    one = json.loads(captured["recipe"]())
    assert one["result"]["rows"] < recipe["result"]["rows"]
    assert "id" in one["analysis"]["text"]


def test_group_bars_redraw_from_their_csv(monkeypatch, tmp_path):
    _at, captured = _open(
        monkeypatch,
        "group_means_",
        {"group", "sem"},
        corpus_subtab="Groups",
        cmp21_chart="Bars",
        cmp21_spread="SD",
    )
    recipe, table = tmp_path / "g.recipe.json", tmp_path / "g.csv"
    recipe.write_text(captured["recipe"](), encoding="utf-8")
    table.write_bytes(captured["csv"]())
    saved = pd.read_csv(table)
    fig = api.plot_analysis_recipe(recipe, table)
    (bars,) = fig.data
    assert bars.type == "bar"
    np.testing.assert_allclose(bars.y, saved["mean"])
    np.testing.assert_allclose(bars.error_y.array, saved["sd"])
    np.testing.assert_allclose(saved["sem"], saved["sd"] / np.sqrt(saved["n"]))


def test_group_bars_without_error_bars_redraw_from_their_csv(monkeypatch, tmp_path):
    at, captured = _open(
        monkeypatch,
        "group_means_",
        {"group", "sem"},
        corpus_subtab="Groups",
        cmp21_chart="Bars",
        cmp21_spread="None",
    )
    assert any(c.value == "Bars show means." for c in at.caption)
    recipe, table = tmp_path / "g.recipe.json", tmp_path / "g.csv"
    recipe.write_text(captured["recipe"](), encoding="utf-8")
    table.write_bytes(captured["csv"]())
    (bars,) = api.plot_analysis_recipe(recipe, table).data
    np.testing.assert_allclose(bars.y, pd.read_csv(table)["mean"])
    assert bars.error_y.array is None
    assert list(bars.customdata) == ["", ""]


def test_a_word_profile_without_its_band_replays(monkeypatch, tmp_path):
    _at, captured = _open(
        monkeypatch,
        "cohort_profile_",
        {"word_id", "enough"},
        corpus_subtab="Per text",
        ptext_view="Cohort profile",
        ptext3_spread="None",
    )
    recipe, fig = _replayed(captured, tmp_path)
    assert recipe["analysis"]["spread"] == "None"
    assert not {"lo", "hi"} & set(recipe["figure"]["columns"])
    (line,) = fig.data
    assert line.mode == "lines+markers"
    assert "band" not in fig.layout.title.text
    assert "spread" not in fig.layout.title.text


_TRENDS = {
    "trend": (
        "group_trend_",
        {"trial_index", "n_trials"},
        {"groups_compare": False, "pgrp_view": "Group trend"},
        "pgrp17_spread",
    ),
    "time": (
        "over_time_",
        {"x", "n"},
        {"prdr_view": "Fixation duration over time"},
        "prdr9_spread",
    ),
}


@pytest.mark.parametrize("spread", ["SEM", "None"])
@pytest.mark.parametrize("kind", list(_TRENDS))
def test_a_trend_draws_its_band_unless_spread_is_none(
    kind, spread, monkeypatch, tmp_path
):
    prefix, columns, state, key = _TRENDS[kind]
    subtab = "Groups" if kind == "trend" else "Per participant"
    at, captured = _open(
        monkeypatch,
        prefix,
        columns,
        corpus_subtab=subtab,
        **state,
        **{key: spread},
    )
    band = spread == "SEM"
    assert any("±1 SEM" in c.value for c in at.caption) is band
    assert ("spread" in json.loads(captured["recipe"]())["analysis"]) is not band
    table = tmp_path / "trend.csv"
    table.write_bytes(captured["csv"]())
    fig = api.plot_corpus_figure(pd.read_csv(table), kind=kind)
    assert [t.fill for t in fig.data] == (["toself", None] if band else [None])


def test_a_groups_word_profile_can_leave_its_band_out(monkeypatch):
    _at, captured = _open(
        monkeypatch,
        "group_profile_",
        {"word_id", "enough"},
        corpus_subtab="Groups",
        groups_compare=False,
        pgrp_view="Word profile",
        pgrp15_spread="None",
    )
    header = captured["csv"]().decode().splitlines()[0].split(",")
    assert "value" in header and not {"lo", "hi"} & set(header)
