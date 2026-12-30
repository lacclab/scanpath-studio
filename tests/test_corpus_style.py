"""A Corpus Analysis figure's Chart layout, and the recipe that redraws it.

The style is checked as a value (what it takes and refuses), as what it does
to a figure, and end to end: Groups → Overlaid word profiles drawn in the app
with a layout, its recipe replayed and its figure redrawn by the API and the
CLI.
"""

from __future__ import annotations

import functools
import json

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio.analysis.aggregation import MEASURES, two_group_cohort_profiles
from scanpath_studio.figures import corpus_style
from scanpath_studio.figures.corpus_style import LEGEND_NAMES_ANNOTATION, CorpusStyle
from tests import made_up_study

streamlit_testing = pytest.importorskip("streamlit.testing.v1")

GREEN, ORANGE = "#55a868", "#dd8452"


@pytest.fixture(scope="module")
def example():
    return made_up_study.load(names="canonical")


@pytest.fixture(scope="module")
def profiles(example):
    words, _ = example
    return two_group_cohort_profiles(
        words,
        "text_id",
        "bees",
        MEASURES["tfd"],
        spec_a={"reader_group": ["L1"]},
        spec_b={"reader_group": ["L2"]},
        label_a="Native",
        label_b="Non-native",
    )


def test_overlaid_profiles_are_each_groups_cohort_profile(example, profiles):
    from scanpath_studio.analysis.aggregation import cohort_word_profile

    words, _ = example
    native = cohort_word_profile(
        words[words["reader_group"].eq("L1")], "text_id", "bees", MEASURES["tfd"]
    )
    got = profiles.loc[profiles["group"].eq("Native")].drop(columns="group")
    pd.testing.assert_frame_equal(got.reset_index(drop=True), native)
    assert profiles["group"].unique().tolist() == ["Native", "Non-native"]


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"colour": "#000000"}, "Unknown figure style"),
        ({"height": 0}, "positive"),
        ({"height": 12.5}, "whole number"),
        ({"height": True}, "whole number"),
        ({"x_range": [5, 1]}, "lower to a higher"),
        ({"y_range": [0]}, "two numbers"),
        ({"y_axis_title_position": "below"}, "side, above"),
        ({"font_color": "red"}, "#rrggbb"),
        ({"legend": {"position": "middle"}}, "legend position"),
        ({"legend": {"position": "auto", "arrangement": "grid"}}, "arrangement"),
        ({"chart_title": "x" * 301}, "longer than"),
        ({"marker_size": float("nan")}, "positive"),
        ({"legend_names_colored": "yes"}, "true or false"),
        ({"marker_opacity": 1.5}, "at most 1"),
        ({"marker_opacity": 0}, "positive"),
        ({"trend_line_width": -2}, "positive"),
        ({"axis_lines": 1}, "true or false"),
    ],
)
def test_a_style_value_its_field_does_not_take_is_refused(values, message):
    with pytest.raises(ValueError, match=message):
        corpus_style.from_mapping(values)


def test_titles_from_a_file_lose_their_links_and_keep_their_layout_tags():
    style = corpus_style.from_mapping(
        {"chart_title": 'Bees<br><sup>by word</sup> <a href="https://x.test">go</a>'}
    )
    assert style.chart_title == "Bees<br><sup>by word</sup> go"


def test_a_default_style_leaves_the_figure_as_built(profiles):
    built = sps.plot_corpus_figure(profiles, kind="profile", series_col="group")
    assert CorpusStyle().is_default
    styled = corpus_style.apply(
        sps.plot_corpus_figure(profiles, kind="profile", series_col="group"),
        CorpusStyle(),
        "profile",
    )
    assert styled.to_json() == built.to_json()


def test_a_chart_is_drawn_in_the_app_font_not_the_stimulus_font(profiles):
    from scanpath_studio.figures.figure_style import CHART_FONT_FAMILY, FONT_FAMILY
    from scanpath_studio.ui import corpus_tab

    fig = sps.plot_corpus_figure(profiles, kind="profile", series_col="group")
    assert fig.layout.font.family == CHART_FONT_FAMILY
    assert CHART_FONT_FAMILY.startswith("'Source Sans'")
    # An unquoted name with a number in it voids the whole CSS list.
    *names, generic = [name.strip() for name in CHART_FONT_FAMILY.split(",")]
    assert generic == "sans-serif"
    assert all(name[0] == name[-1] == "'" for name in names)
    # The page's charts take the same font whatever the canvas draws the text
    # in; the stimulus font stays on the context for the word panels.
    ctx = corpus_tab.CorpusContext(
        pd.DataFrame(), pd.DataFrame(), {}, 1000, 460, 16, FONT_FAMILY
    )
    assert ctx.fonts["font_family"] == CHART_FONT_FAMILY
    assert ctx.font_family == FONT_FAMILY
    named = sps.plot_corpus_figure(
        profiles, kind="profile", series_col="group", font_family="Carlito"
    )
    assert named.layout.font.family == "Carlito"


def test_the_style_reaches_titles_axes_marks_and_size(example):
    from scanpath_studio.analysis.aggregation import corpus_overview

    words, _ = example
    table = corpus_overview(words, MEASURES["tfd"], "text")
    fig = sps.plot_corpus_figure(
        table,
        kind="overview",
        series_col=table.columns[0],
        height=480,
        chart_title="",
        x_axis_title="Reading time per word (ms)",
        x_tick_count=5,
        x_tick_suffix=" ms",
        x_range=(50, 350),
        font_color="#111111",
        marker_size=18,
        error_bar_thickness=3,
        error_bar_width=8,
    )
    layout = fig.layout
    assert layout.height == 480
    assert not layout.title.text
    assert layout.xaxis.title.text == "Reading time per word (ms)"
    assert (layout.xaxis.nticks, layout.xaxis.ticksuffix) == (5, " ms")
    assert tuple(layout.xaxis.range) == (50, 350)
    assert layout.font.color == "#111111"
    # The overview names its texts on y, whatever the tick settings.
    assert layout.yaxis.tickmode == "array"
    (trace,) = fig.data
    assert trace.marker.size == 18
    assert (trace.error_x.thickness, trace.error_x.width) == (3, 8)


def test_a_word_range_draws_those_words_and_the_y_title_goes_above(profiles):
    fig = sps.plot_corpus_figure(
        profiles,
        kind="profile",
        series_col="group",
        x_range=(1, 25),
        y_axis_title="Reading time (ms)",
        y_axis_title_position="above",
        y_tick_count=3,
    )
    lines = [t for t in fig.data if t.mode == "lines+markers"]
    assert [t.name for t in lines] == ["Native", "Non-native"]
    assert all(max(t.x) == 25 and min(t.x) == 1 for t in lines)
    assert not fig.layout.yaxis.title.text
    (above,) = [a for a in fig.layout.annotations if a.text == "Reading time (ms)"]
    assert (above.xanchor, above.yanchor, above.y) == ("left", "bottom", 1)
    assert fig.layout.yaxis.nticks == 3


def test_the_legend_moves_or_turns_into_names_in_series_colors(profiles):
    placed = sps.plot_corpus_figure(
        profiles,
        kind="profile",
        series_col="group",
        legend="top-right-inside,stacked,20",
    ).layout.legend
    assert (placed.x, placed.y, placed.xanchor, placed.yanchor) == (
        1,
        1,
        "right",
        "top",
    )
    assert (placed.orientation, placed.font.size) == ("v", 20)
    named = sps.plot_corpus_figure(
        profiles,
        kind="profile",
        series_col="group",
        colors=(GREEN, ORANGE),
        legend={"position": "top-right-inside", "arrangement": "stacked", "size": 20},
        legend_names_colored=True,
    )
    assert named.layout.showlegend is False
    (key,) = [a for a in named.layout.annotations if a.name == LEGEND_NAMES_ANNOTATION]
    assert f"color:{GREEN}" in key.text and "Non-native" in key.text
    assert key.text.index("Native") < key.text.index("<br>") < key.text.index(ORANGE)


def _names_above(profiles, arrangement, spot="top-right", legend_size=None, **style):
    fig = sps.plot_corpus_figure(
        profiles,
        kind="profile",
        series_col="group",
        y_axis_title="Reading time (ms)",
        y_axis_title_position="above",
        legend={
            "position": f"{spot}-outside",
            "arrangement": arrangement,
            "size": legend_size,
        },
        legend_names_colored=True,
        font_family="Carlito, Calibri, sans-serif",
        **style,
    )
    (names,) = [a for a in fig.layout.annotations if a.name == LEGEND_NAMES_ANNOTATION]
    (title,) = [a for a in fig.layout.annotations if a.text == "Reading time (ms)"]
    return fig, names, title


@pytest.mark.parametrize("arrangement", ["stacked", "side-by-side"])
def test_names_above_the_plot_share_the_y_titles_row_and_get_room(
    profiles, arrangement
):
    fig, names, title = _names_above(
        profiles, arrangement, canvas_width=1000, base_font_size=60, height=480
    )
    assert (names.y, names.yanchor, names.xanchor) == (1, "bottom", "right")
    size = fig.layout.font.size
    if arrangement == "stacked":
        # The last name sits on the title's row, the first one line over it.
        assert names.yshift == title.yshift
        assert fig.layout.margin.t >= 2.8 * size + title.yshift
    else:
        # One row as wide as the plot would run into the title: a row higher.
        assert names.yshift > title.yshift
        assert fig.layout.margin.t >= 2.8 * size + title.yshift


@pytest.mark.parametrize("arrangement", ["stacked", "side-by-side"])
@pytest.mark.parametrize("spot", ["top-left", "top-center"])
def test_names_over_the_y_title_go_a_row_higher(profiles, arrangement, spot):
    fig, names, title = _names_above(
        profiles, arrangement, spot, canvas_width=1000, base_font_size=60
    )
    assert names.yshift > title.yshift
    rows = 2 if arrangement == "stacked" else 1
    line = 1.3 * fig.layout.font.size
    assert fig.layout.margin.t >= 1.5 * fig.layout.font.size + rows * line


def test_small_names_go_a_whole_title_line_higher(profiles):
    _, names, title = _names_above(
        profiles,
        "side-by-side",
        "top-left",
        base_font_size=28,
        legend_size=10,
    )
    assert names.yshift >= title.yshift + 1.3 * title.font.size


def test_names_in_one_row_stay_on_the_y_titles_row_when_there_is_room(profiles):
    _, names, title = _names_above(
        profiles, "side-by-side", canvas_width=1600, base_font_size=12
    )
    assert names.yshift == title.yshift


@pytest.fixture(scope="module")
def word_lengths(example):
    from scanpath_studio.analysis.aggregation import word_measure_vs_feature

    words, _ = example
    words = words.assign(word_length=words["text"].astype(str).str.len())
    return word_measure_vs_feature(
        words, "text_id", "bees", MEASURES["tfd"], "word_length"
    )


def test_a_feature_chart_states_r_inside_the_plot_and_takes_its_marks(word_lengths):
    from scanpath_studio.figures.corpus_figures import CORRELATION_ANNOTATION

    fig = sps.plot_corpus_figure(
        word_lengths,
        kind="feature",
        measure_label="Reading time (ms)",
        feature_label="Word length (letters)",
        chart_title="",
        marker_size=14,
        marker_opacity=0.9,
        trend_line_width=4,
        axis_lines=True,
        y_range=(0, 600),
        colors=[GREEN],
    )
    (note,) = [a for a in fig.layout.annotations if a.name == CORRELATION_ANNOTATION]
    r = word_lengths["value"].corr(word_lengths["feature"])
    assert note.text == f"r = {r:.2f}, n = {len(word_lengths)}"
    # Hidden, the title takes nothing the plot needs with it.
    assert not fig.layout.title.text
    dots, trend = fig.data
    assert (dots.marker.size, dots.marker.opacity, dots.marker.color) == (
        14,
        0.9,
        GREEN,
    )
    assert trend.line.width == 4
    assert tuple(fig.layout.yaxis.range) == (0, 600)
    assert fig.layout.xaxis.showline and fig.layout.yaxis.ticks == "outside"
    assert fig.layout.xaxis.title.text == "Word length (letters)"


def test_a_categorical_feature_draws_a_box_per_category(word_lengths):
    fig = sps.plot_corpus_figure(
        word_lengths.assign(
            feature=word_lengths["feature"].gt(4).map({True: "long", False: "short"})
        ),
        kind="feature",
        categorical=True,
    )
    assert sorted(trace.name for trace in fig.data) == ["long", "short"]
    assert {trace.type for trace in fig.data} == {"box"}
    with pytest.raises(ValueError, match="'feature'"):
        sps.plot_corpus_figure(word_lengths.drop(columns="feature"), kind="feature")


def test_the_corpus_command_draws_a_feature_chart(word_lengths, tmp_path):
    from scanpath_studio import cli

    table = tmp_path / "feature.csv"
    word_lengths.to_csv(table, index=False)
    out = tmp_path / "feature.html"
    cli.main(
        [
            "corpus",
            "--input",
            str(table),
            "--kind",
            "feature",
            "--feature-label",
            "Word length (letters)",
            "--marker-opacity",
            "0.8",
            "--trend-line-width",
            "3",
            "--axis-lines",
            "-o",
            str(out),
        ]
    )
    page = out.read_text(encoding="utf-8")
    assert "Word length (letters)" in page and '"showline":true' in page


def test_the_corpus_command_takes_the_layout_flags(profiles, tmp_path):
    from scanpath_studio import cli

    table = tmp_path / "profiles.csv"
    profiles.to_csv(table, index=False)
    out = tmp_path / "profiles.html"
    cli.main(
        [
            "corpus",
            "--input",
            str(table),
            "--kind",
            "profile",
            "--series-col",
            "group",
            "--x-range",
            "1",
            "25",
            "--y-axis-title",
            "Reading time (ms)",
            "--y-axis-title-position",
            "above",
            "--legend",
            "top-right-inside",
            "--legend-names-colored",
            "--height",
            "480",
            "--chart-title",
            "",
            "-o",
            str(out),
        ]
    )
    assert "Reading time (ms)" in out.read_text(encoding="utf-8")
    with pytest.raises(SystemExit, match="Font color"):
        cli.main(
            [
                "corpus",
                "--input",
                str(table),
                "--kind",
                "profile",
                "--font-color",
                "red",
                "-o",
                str(out),
            ]
        )


def _overlay_app():
    import streamlit as st

    from scanpath_studio.ui import corpus_tab
    from tests import made_up_study

    token = corpus_tab._RECIPE_CONTEXT.set(
        {
            "dataset": {"source": made_up_study.NAME},
            "section": "Groups",
            "selection": {},
        }
    )
    try:
        corpus_tab.render_group_comparison_tab(
            corpus_tab.CorpusContext(
                st.session_state["words"],
                st.session_state["fix"],
                # The module's constants: AppTest runs this function's source alone.
                {"fixation_color": "#55a868", "saccade_color": "#dd8452"},
                1000,
                460,
                60,
                "Carlito, sans-serif",
                layout_host=st.container(),
            )
        )
    finally:
        corpus_tab._RECIPE_CONTEXT.reset(token)


#: The Two groups panel's Chart layout, as the app's widgets hold it.
_LAYOUT = {
    "cmp23_layout_height": 480,
    "cmp23_layout_chart_title_on": False,
    "cmp23_layout_x_axis_title": "Word position in text",
    "cmp23_layout_y_axis_title": "Reading time (ms)",
    "cmp23_layout_y_axis_title_position": "above",
    "cmp23_layout_y_tick_count": 3,
    "cmp23_layout_x_range_low": 1.0,
    "cmp23_layout_x_range_high": 25.0,
    "cmp23_layout_legend_position": "top-right-inside",
    "cmp23_layout_legend_names_colored": True,
}


@pytest.mark.parametrize("spread", ["SD", "None"])
def test_overlaid_profiles_recipe_replays_the_table_and_redraws_the_figure(
    spread, example, tmp_path, monkeypatch
):
    from scanpath_studio import api, cli
    from scanpath_studio.ui import corpus_tab

    captures = {}

    def capture(func, *args, **kwargs):
        fn = functools.partial(func, *args, **kwargs)
        if func is corpus_tab._recipe_json and args[2].startswith("overlaid_"):
            captures["recipe"] = fn
        if func is corpus_tab._tidy_csv and "group" in args[0]:
            captures["csv"] = fn
        return fn

    monkeypatch.setattr(corpus_tab, "partial", capture)
    monkeypatch.setattr(
        corpus_tab, "_chart", lambda fig, **_: captures.setdefault("figure", fig)
    )
    monkeypatch.setattr(
        corpus_tab,
        "_render_group_definition",
        lambda *a, **k: (
            {"reader_group": ["L1"]},
            {"reader_group": ["L2"]},
            "Native",
            "Non-native",
        ),
    )
    at = streamlit_testing.AppTest.from_function(_overlay_app)
    at.session_state["words"], at.session_state["fix"] = example
    at.session_state["cmp_view"] = "Overlaid word profiles"
    at.session_state["cmp_text"] = "bees"
    at.session_state["cmp23_spread"] = spread
    for key, value in _LAYOUT.items():
        at.session_state[key] = value
    at.run(timeout=90)
    assert not at.exception, at.exception
    recipe = json.loads(captures["recipe"]())
    figure = recipe["figure"]
    assert figure["kind"] == "profile"
    bands = [t for t in captures["figure"].data if t.fill == "toself"]
    assert bool(bands) is (spread == "SD")
    assert figure["colors"] == [GREEN, ORANGE]
    assert figure["x_range"] == [1.0, 25.0]
    assert figure["chart_title"] == ""
    assert [g["label"] for g in recipe["analysis"]["groups"]] == [
        "Native",
        "Non-native",
    ]

    saved, table = tmp_path / "overlay.recipe.json", tmp_path / "overlay.csv"
    saved.write_text(json.dumps(recipe), encoding="utf-8")
    table.write_bytes(captures["csv"]())
    replayed = api.run_analysis_recipe(saved, *made_up_study.load())
    assert replayed.to_csv(index=False, lineterminator="\n").encode() == (
        table.read_bytes()
    )
    drawn, redrawn = captures["figure"], api.plot_analysis_recipe(saved, table)
    assert redrawn.layout.to_plotly_json() == drawn.layout.to_plotly_json(), (
        redrawn.layout,
        drawn.layout,
    )
    for app_trace, recipe_trace in zip(drawn.data, redrawn.data, strict=True):
        assert list(app_trace.x) == list(recipe_trace.x)
        assert recipe_trace.line.color == app_trace.line.color

    out = tmp_path / "figure.html"
    cli.main(
        [
            "recipe",
            str(saved),
            *made_up_study.flags(),
            "-o",
            str(tmp_path / "re.csv"),
            "--figure",
            str(out),
        ]
    )
    assert "Non-native" in out.read_text(encoding="utf-8")
    redraw = tmp_path / "redraw.html"
    cli.main(
        [
            "corpus",
            "--input",
            str(table),
            "--recipe",
            str(saved),
            "--height",
            "300",
            "-o",
            str(redraw),
        ]
    )
    assert '"height":300' in redraw.read_text(encoding="utf-8")


def test_a_recipe_without_a_figure_says_so(profiles):
    from scanpath_studio.analysis.analysis_recipe import build_analysis_recipe

    recipe = build_analysis_recipe(
        app_version="1",
        dataset={},
        trial_filters=[],
        pool={},
        analysis={},
        table_file="t.csv",
        counts={"rows": 1},
    )
    with pytest.raises(ValueError, match="no figure"):
        sps.plot_analysis_recipe(recipe, profiles)
    recipe["figure"] = {"kind": "profile", "secret": 1}
    with pytest.raises(ValueError, match="Unsupported figure setting"):
        sps.plot_analysis_recipe(recipe, profiles)


def test_a_split_group_takes_the_name_typed_for_it(example):
    def page():
        import streamlit as st

        from scanpath_studio.ui import corpus_tab

        corpus_tab.render_group_comparison_tab(
            corpus_tab.CorpusContext(
                st.session_state["words"],
                st.session_state["fix"],
                {},
                700,
                460,
                14,
                "Arial",
            )
        )

    at = streamlit_testing.AppTest.from_function(page)
    at.session_state["words"], at.session_state["fix"] = example
    for key, value in {
        "cmp_mode": "Split a field",
        "cmp_field": "reader_group",
        "cmp_a": ["L1"],
        "cmp_b": ["L2"],
        "cmp_a_label": "Native",
    }.items():
        at.session_state[key] = value
    at.run(timeout=90)
    assert not at.exception, at.exception
    caption = " ".join(c.value for c in at.caption)
    assert "Group A (Native)" in caption
    assert "group = L2)" in caption.replace("&#95;", "_")


def test_a_redrawn_overview_keeps_its_ids_as_written(tmp_path):
    from scanpath_studio.analysis.analysis_recipe import build_analysis_recipe

    table = pd.DataFrame(
        {
            "participant_id": ["007", "010"],
            "value": [2.0, 1.0],
            "lo": [1.0, 0.5],
            "hi": [3.0, 2.0],
        }
    )
    path = tmp_path / "overview.csv"
    table.to_csv(path, index=False)
    recipe = build_analysis_recipe(
        app_version="1",
        dataset={},
        trial_filters=[],
        pool={},
        analysis={},
        table_file="overview.csv",
        counts={"rows": 2, "headers": list(table)},
        figure={
            "kind": "overview",
            "series_col": "participant_id",
            "columns": list(table),
        },
    )
    fig = sps.plot_analysis_recipe(recipe, path)
    assert list(fig.layout.yaxis.ticktext) == ["007", "010"]


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        ({"legend": 5}, "legend must be an object"),
        ({"legend": [1, 2]}, "legend must be an object"),
        ({"x_range": 5}, "two numbers"),
        ({"height": "9"}, "whole number"),
    ],
)
def test_a_malformed_recipe_figure_is_a_value_error(profiles, setting, message):
    from scanpath_studio.analysis.analysis_recipe import build_analysis_recipe

    recipe = build_analysis_recipe(
        app_version="1",
        dataset={},
        trial_filters=[],
        pool={},
        analysis={},
        table_file="t.csv",
        counts={"rows": 1},
        figure={"kind": "profile", "series_col": "group", **setting},
    )
    with pytest.raises(ValueError, match=message):
        sps.plot_analysis_recipe(recipe, profiles)


def test_a_one_series_profile_keeps_its_legend_hidden_when_placed(profiles):
    native = profiles.loc[profiles["group"].eq("Native")].drop(columns="group")
    fig = sps.plot_corpus_figure(native, kind="profile", legend="top-left-inside")
    assert not any(trace.showlegend for trace in fig.data)


def test_a_flagged_color_replaces_only_its_own_in_a_recipe_figure():
    import argparse

    from scanpath_studio.cli import _flagged_colors

    args = argparse.Namespace(primary_color=None, secondary_color="#000000")
    assert _flagged_colors(args, [GREEN, ORANGE]) == [GREEN, "#000000"]


def test_a_group_name_is_cleared_when_its_values_change(example):
    def page():
        import streamlit as st

        from scanpath_studio.ui import corpus_tab

        corpus_tab.render_group_comparison_tab(
            corpus_tab.CorpusContext(
                st.session_state["words"],
                st.session_state["fix"],
                {},
                700,
                460,
                14,
                "Arial",
            )
        )

    at = streamlit_testing.AppTest.from_function(page)
    at.session_state["words"], at.session_state["fix"] = example
    for key, value in {
        "cmp_mode": "Split a field",
        "cmp_field": "reader_group",
        "cmp_a": ["L1"],
        "cmp_b": ["L2"],
        "cmp_a_label": "Native",
    }.items():
        at.session_state[key] = value
    at.run(timeout=90)
    at.session_state["cmp_a"], at.session_state["cmp_b"] = ["L2"], ["L1"]
    at.run(timeout=90)
    assert not at.exception, at.exception
    caption = " ".join(c.value for c in at.caption).replace("&#95;", "_")
    assert "Native" not in caption
    assert "Group A (reader_group = L2)" in caption
