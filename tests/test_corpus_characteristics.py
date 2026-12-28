"""Texts → Text characteristics: the texts' own properties by text."""

from __future__ import annotations

import functools
import json

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from scanpath_studio import api, cli
from scanpath_studio.dataio.data import TEXT_ID_MAPPED
from scanpath_studio.dataio.dataset_overview import (
    characteristic_columns,
    text_characteristics,
)
from scanpath_studio.figures.corpus_figures import OVERVIEW_VISIBLE_ROWS
from scanpath_studio.ui import corpus_tab
from tests.conftest import APP_SCRIPT, editor_key

SECTION = "Text characteristics"


def _words() -> pd.DataFrame:
    """Two readers of a two-word text and one of a three-word text, whose
    last word has no frequency."""
    rows = [
        (reader, text, i, word, frequency)
        for reader, text, words in (
            ("a", "short", [("the", 7.0), ("farm", 5.0)]),
            ("b", "short", [("the", 7.0), ("farm", 5.0)]),
            ("a", "long", [("wolves", 4.0), ("sleep", 5.0), ("1995", None)]),
        )
        for i, (word, frequency) in enumerate(words)
    ]
    frame = pd.DataFrame(
        rows, columns=["participant_id", "text_id", "word_id", "text", "freq"]
    )
    frame["wordfreq_frequency"] = frame.pop("freq")
    frame["trial_id"] = frame["text_id"]
    return frame


def test_each_text_counts_once_however_many_read_it():
    table = text_characteristics(_words()).set_index("Text ID")
    assert table["# Words"].to_dict() == {"short": 2, "long": 3}
    # The word without a value counts as a word and not towards the mean.
    assert table["Mean word frequency (wordfreq)"].to_dict() == {
        "short": 6.0,
        "long": 4.5,
    }
    assert set(characteristic_columns(_words()).values()) == set(table.columns)


def test_texts_are_the_ones_the_reading_measures_are_grouped_by():
    """Two passages numbered 1 within their articles stay two texts."""
    words = _words()
    words["unique_text_id"] = words["text_id"]
    words["text_id"] = "1"
    table = text_characteristics(words).set_index("Text ID")
    assert table["# Words"].to_dict() == {"short": 2, "long": 3}


def test_rows_without_a_mapped_text_are_left_out():
    words = _words()
    words[TEXT_ID_MAPPED] = words["text_id"].eq("long")
    assert text_characteristics(words)["Text ID"].tolist() == ["long"]
    words[TEXT_ID_MAPPED] = False
    assert text_characteristics(words).empty


def test_an_infinite_feature_value_counts_as_missing():
    words = _words()
    words.loc[words["text"].eq("wolves"), "wordfreq_frequency"] = float("-inf")
    table = text_characteristics(words).set_index("Text ID")
    assert table["Mean word frequency (wordfreq)"].to_dict() == {
        "short": 6.0,
        "long": 5.0,
    }


def test_overview_without_a_spread_draws_the_values_alone(tmp_path):
    table = text_characteristics(_words())
    fig = api.plot_corpus_figure(
        table,
        kind="overview",
        series_col="Text ID",
        value_col="# Words",
        overview_spread="none",
    )
    (trace,) = fig.data
    assert list(trace.x) == [3, 2]
    assert list(fig.layout.yaxis.ticktext) == ["long", "short"]
    assert trace.error_x.array is None
    assert "Mean" not in trace.hovertemplate
    with pytest.raises(ValueError, match="Only overview and ranked figures"):
        api.plot_corpus_figure(
            table, kind="distribution", value_col="# Words", overview_spread="none"
        )
    source, out = tmp_path / "texts.csv", tmp_path / "words.html"
    table.to_csv(source, index=False)
    cli.main(
        ["corpus", "--input", str(source), "--kind", "overview"]
        + ["--overview-spread", "none", "--series-col", "Text ID"]
        + ["--value-col", "# Words", "-o", str(out)]
    )
    assert out.stat().st_size


def _open(**query):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    at._page_hash = calc_hash("corpus-analysis")
    at.query_params.update(query)
    return at.run()


def test_the_link_reopens_the_characteristic_and_back_returns_to_measures():
    at = _open()
    at.button(key="corpus_open_characteristics").click().run()
    assert not at.exception
    assert at.query_params["corpus_subtab"] == SECTION
    picker = at.selectbox(key=editor_key(at, "corpus_characteristic"))
    assert picker.value == "n_words"
    assert "corpus_characteristic" not in at.query_params
    picker.select("wordfreq_frequency").run()
    address = dict(at.query_params)
    assert address["corpus_characteristic"] == "wordfreq_frequency"

    reopened = _open(**address)
    assert not reopened.exception
    key = editor_key(reopened, "corpus_characteristic")
    assert reopened.selectbox(key=key).value == "wordfreq_frequency"
    reopened.button(key="corpus_back_to_summary").click().run()
    assert not reopened.exception
    assert reopened.session_state["corpus_subtab"] == "Overview"
    assert not {"corpus_subtab", "corpus_characteristic"} & set(reopened.query_params)


def test_a_link_naming_an_unknown_characteristic_opens_the_first():
    at = _open(corpus_subtab=SECTION, corpus_characteristic="nope")
    assert not at.exception
    key = editor_key(at, "corpus_characteristic")
    assert at.selectbox(key=key).value == "n_words"


def test_without_a_mapped_text_the_link_opens_the_overview(monkeypatch):
    from scanpath_studio.ui import corpus_navigation as nav

    real = nav.render_chooser
    monkeypatch.setattr(
        nav, "render_chooser", lambda host, **kw: real(host, **kw | {"has_text": False})
    )
    at = _open(corpus_subtab=SECTION)
    assert not at.exception
    assert at.session_state["corpus_subtab"] == "Overview"
    assert at.session_state["corpus_group_by"] == "Participant"


def test_the_recipe_replays_the_table_of_one_screen_and_its_chart(
    tmp_path, monkeypatch
):
    captured = {}

    def capture(func, *args, **kwargs):
        callback = functools.partial(func, *args, **kwargs)
        if func is corpus_tab._recipe_json:
            captured["recipe"] = callback
        if func is corpus_tab._tidy_csv:
            captured["csv"] = callback
        return callback

    monkeypatch.setattr(corpus_tab, "partial", capture)
    at = _open(corpus_subtab=SECTION, corpus_characteristic="wordfreq_frequency")
    at.session_state["corpus_characteristics_table"] = True
    at.selectbox(key=editor_key(at, "corpus_characteristic_screen")).select(
        "Paragraph"
    ).run()
    assert not at.exception

    saved = tmp_path / "texts.recipe.json"
    saved.write_text(captured["recipe"]())
    recipe = json.loads(saved.read_bytes())
    assert recipe["analysis"] == {
        "section": SECTION,
        "view": SECTION,
        "screen": "Paragraph",
    }
    out = tmp_path / "texts.csv"
    cli.main(["recipe", str(saved), "--sample", "-o", str(out)])
    assert out.read_bytes() == captured["csv"]()
    table = pd.read_csv(out)
    fig = api.plot_analysis_recipe(saved, out)
    ranked = sorted(table["Mean word frequency (wordfreq)"], reverse=True)
    assert list(fig.data[0].x) == ranked[:OVERVIEW_VISIBLE_ROWS]
    assert fig.data[0].error_x.array is None

    recipe["analysis"]["screen"] = "elsewhere"
    with pytest.raises(ValueError, match="No text has the recipe's screen"):
        api.run_analysis_recipe(recipe, *api.load_sample_data())
