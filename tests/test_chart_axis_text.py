"""A chart's axis titles, ticks and range, and the figure's text colour, on
every surface: the builders, ``render``, the link, the settings file and the
rail.

A title is ``None`` (the axis's field), ``""`` (hidden) or the text given; the
rail keeps the typed text and a show switch, which a link and a settings file
carry too.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import plotly.graph_objects as go
import pytest
from hypothesis import given
from hypothesis import strategies as st

from scanpath_studio import api, cli
from scanpath_studio.figures import rail_settings, saved_view
from scanpath_studio.figures.axis_style import ABOVE_TITLE_NAME
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.settings_kinds import read_link_value
from scanpath_studio.figures.view_links import options_state

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

#: The "Gaze over time" panel of the paper's Figure 1.
PANEL = {
    "x_axis_title": "",
    "x_tick_step": 1,
    "x_tick_suffix": " s",
    "chart_x_range": (-0.05, 3.05),
    "y_axis_title": "Position (px)",
    "y_axis_title_position": "above",
    "y_tick_step": 200,
    "font_color": "#111111",
}
CHART = {"x_field": "@elapsed_seconds", "y_field": "x"}


@pytest.fixture(scope="module")
def sample():
    data = api.load_sample_data()
    pid, tid = api.list_trials(data.words, data.fixations).iloc[0]
    return data.words, data.fixations, pid, tid


def _above(fig: go.Figure) -> list[go.layout.Annotation]:
    return [
        a for a in fig.layout.annotations if str(a.name).startswith(ABOVE_TITLE_NAME)
    ]


class TestTheBuilders:
    def test_the_static_chart_takes_them(self, sample):
        fig = api.plot_scanpath(*sample, **CHART, **PANEL)
        x, y = fig.layout.xaxis, fig.layout.yaxis
        assert x.title.text is None
        assert (x.tickmode, x.dtick, x.ticksuffix) == ("linear", 1, " s")
        assert tuple(x.range) == (-0.05, 3.05)
        assert y.dtick == 200
        assert [a.text for a in _above(fig)] == ["Position (px)"]
        assert y.title.text is None
        assert fig.layout.font.color == "#111111"

    def test_defaults_draw_the_builders_own_chart(self, sample):
        fig = api.plot_scanpath(*sample, **CHART)
        assert fig.layout.xaxis.title.text == "Time since first trial fixation (s)"
        assert fig.layout.xaxis.dtick is None
        assert fig.layout.font.color is None
        assert _above(fig) == []

    def test_a_title_of_only_spaces_is_the_fields_name(self, sample):
        fig = api.plot_scanpath(*sample, **CHART, x_axis_title="   ")
        assert fig.layout.xaxis.title.text == "Time since first trial fixation (s)"

    @pytest.mark.parametrize("view", [CHART, {}])
    def test_the_text_colour_reaches_the_legends(self, sample, view):
        fig = api.plot_scanpath(
            *sample, **view, font_color="#ff0000", color_by="duration_ms"
        )
        assert fig.layout.legend.font.color == "#ff0000"
        default = api.plot_scanpath(*sample, **view)
        assert default.layout.legend.font.color == "#000000"

    def test_a_reversed_chart_axis_keeps_its_direction(self, sample):
        fig = api.plot_scanpath(
            *sample, **CHART, reverse_y_axis=True, chart_y_range=(100, 900)
        )
        assert tuple(fig.layout.yaxis.range) == (900.0, 100.0)

    def test_the_screen_view_ignores_them(self, sample):
        plain = api.plot_scanpath(*sample)
        styled = api.plot_scanpath(*sample, **{**PANEL, "font_color": None})
        assert styled.layout.xaxis.to_plotly_json() == (
            plain.layout.xaxis.to_plotly_json()
        )
        assert _above(styled) == []

    def test_each_compared_panel_takes_them_over_its_name(self, sample):
        words, fixations, pid, tid = sample
        fig = api.compare_scanpaths(
            words, fixations, (pid, tid), (pid, tid), layout="side by side",
            **CHART, **PANEL,
        )  # fmt: skip
        assert fig.layout.xaxis2.ticksuffix == " s"
        notes = _above(fig)
        assert len(notes) == 2
        # Raised over the panel names, which sit on the plot's top edge.
        assert all(note.yshift > 10 for note in notes)


def test_the_cli_flags_reach_the_builder(monkeypatch, tmp_path):
    captured: list[dict] = []

    def fake_plot(*args, **kwargs):
        captured.append(kwargs)
        return go.Figure()

    monkeypatch.setattr(api, "plot_scanpath", fake_plot)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **kwargs: Path(path))
    cli.main(
        [
            "render", "--sample", "--x-field", "@elapsed_seconds", "--y-field", "x",
            "--x-axis-title", "", "--y-axis-title", "Position (px)",
            "--y-axis-title-position", "above", "--x-tick-step", "1",
            "--x-tick-suffix", " s", "--chart-x-range", "-0.05", "3.05",
            "--y-tick-step", "200", "--font-color", "#111111",
            "-o", str(tmp_path / "a.html"),
        ]
    )  # fmt: skip
    got = captured[0]
    assert {name: got[name] for name in PANEL} == {
        **PANEL,
        "x_tick_step": 1.0,
        "y_tick_step": 200.0,
    }


class TestTheRail:
    @pytest.mark.parametrize(
        ("typed", "shown", "title"),
        [
            ("", True, None),
            ("Time", True, "Time"),
            ("Time", False, ""),
            ("", False, ""),
        ],
    )
    def test_a_title_is_the_field_typed_text_or_hidden(self, typed, shown, title):
        state = {"global_x_axis_title": typed, "global_show_x_axis_title": shown}
        assert rail_settings.chart_axis_text(state)["x_axis_title"] == title

    def test_a_blank_step_or_a_range_with_no_width_is_auto(self):
        text = rail_settings.chart_axis_text(
            {"global_x_tick_step": None, "global_chart_x_range": (5.0, 5.0)}
        )
        assert (text["x_tick_step"], text["chart_x_range"]) == (None, None)
        assert text["y_axis_title_position"] == "side"


class TestTheLink:
    def test_a_script_link_carries_a_hidden_title_as_its_switch(self):
        url = api.app_link("D", **PANEL)
        query = parse_qs(urlsplit(url).query, keep_blank_values=True)
        assert query["show_x_axis_title"] == ["0"]
        assert "x_axis_title" not in query
        assert query["y_axis_title"] == ["Position (px)"]
        assert query["x_tick_suffix"] == [" s"]
        assert query["chart_x_range"] == ["-0.05,3.05"]

    def test_the_rail_reads_back_what_the_options_say(self):
        params = {
            param: values[0]
            for param, values in parse_qs(
                urlsplit(api.app_link("D", **PANEL)).query, keep_blank_values=True
            ).items()
            if param not in ("dataset", "v")
        }
        state = dict(read_link_value(p, raw)[:2] for p, raw in params.items())
        text = rail_settings.chart_axis_text(state)
        assert {name: text[name] for name in text if name in PANEL} == {
            name: value for name, value in PANEL.items() if name != "font_color"
        }
        assert state["global_font_color"] == "#111111"

    def test_none_leaves_the_apps_own_title(self):
        assert options_state({"x_axis_title": None}) == {}


@given(
    title=st.text(
        st.characters(whitelist_categories=("L", "N"), whitelist_characters=" ()."),
        max_size=40,
    ),
    shown=st.booleans(),
)
def test_a_title_written_to_a_link_reads_back_the_same(title, shown):
    """What the rail draws for a title survives the link: the typed text and
    its switch, blank or not, mean the same figure on the other side."""
    rail = {"global_y_axis_title": title, "global_show_y_axis_title": shown}
    meant = rail_settings.chart_axis_text(rail)["y_axis_title"]
    url = api.app_link("D", y_axis_title=meant)
    query = parse_qs(urlsplit(url).query, keep_blank_values=True)
    state = {
        key: value
        for param, (raw,) in query.items()
        if param not in ("dataset", "v")
        for key, value, _ in (read_link_value(param, raw),)
    }
    assert rail_settings.chart_axis_text(state)["y_axis_title"] == meant


class TestTheSettingsFile:
    @pytest.mark.parametrize(
        ("stored", "title"),
        [
            ({"x_axis_title": "", "show_x_axis_title": False}, ""),
            ({"x_axis_title": "", "show_x_axis_title": True}, None),
            ({"x_axis_title": "Time"}, "Time"),
            ({"x_axis_title": ""}, None),
        ],
    )
    def test_a_file_hands_the_builder_its_title(self, stored, title):
        options = saved_view._saved_options(
            {**CHART, **stored, "x_tick_step": None}, Mode.STATIC, None
        )
        assert options["x_axis_title"] == title
        assert options["x_tick_step"] is None

    def test_an_exported_figures_file_keeps_a_hidden_title(self):
        from scanpath_studio.figures.plot_config import render_plot_config

        config = render_plot_config(
            {**PANEL, "chart_x_range": [-0.05, 3.05]},
            participant="p",
            trial="t",
            canvas_width=1000,
            canvas_height=800,
            base_font_size=16,
            font_family="monospace",
            **CHART,
        )
        options = config["settings"]
        assert (options["x_axis_title"], options["show_x_axis_title"]) == ("", False)
        assert (options["y_axis_title"], options["show_y_axis_title"]) == (
            "Position (px)",
            True,
        )
        read = saved_view._saved_options(options, Mode.STATIC, None)
        assert {name: read[name] for name in PANEL} == {
            **PANEL,
            "chart_x_range": (-0.05, 3.05),
            "x_tick_step": 1.0,
            "y_tick_step": 200.0,
        }


@pytest.mark.timeout(180)
def test_the_axes_tab_draws_the_titles_and_ticks_menu():
    from tests.conftest import APP_SCRIPT

    at = AppTest.from_file(APP_SCRIPT)
    at.query_params["ui"] = "full"
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.session_state["plot_menu_axis_text"] = True
    at.session_state["global_x_field"] = "order_in_trial"
    at.session_state["global_y_field"] = "duration_ms"
    at.session_state["global_show_x_axis_title"] = False
    at.run(timeout=60)
    assert not at.exception, at.exception

    def drawn(widgets, key):
        (widget,) = [w for w in widgets if w.key and f"_{key}_" in w.key]
        return widget

    assert drawn(at.text_input, "global_x_axis_title").disabled
    assert not drawn(at.text_input, "global_y_axis_title").disabled
    assert drawn(at.selectbox, "global_y_axis_title_position").value == "side"
    assert drawn(at.number_input, "global_x_tick_step").value is None
