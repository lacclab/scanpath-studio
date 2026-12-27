"""The screen view's own axis limits (``x_range`` / ``y_range``), on every surface.

Unset (*Auto*), each axis follows Crop to data: the whole screen, or the data
with its margin. Set, the axis shows exactly that range in screen px.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import parse_qs

import pandas as pd
import plotly.graph_objects as go
import pytest

from scanpath_studio import api, cli
from scanpath_studio.figures.plots import compute_axis_ranges

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

_FIX = pd.DataFrame({"x": [100.0, 1100.0], "y": [200.0, 400.0]})


class TestTheRange:
    @pytest.mark.parametrize("fit_to_monitor", [True, False])
    def test_limits_replace_the_screen_and_the_crop(self, fit_to_monitor):
        x_range, y_range, *extent = compute_axis_ranges(
            2560,
            1440,
            (_FIX, "x", "y"),
            fit_to_monitor=fit_to_monitor,
            x_limits=(300.0, 700.0),
            y_limits=(150.0, 450.0),
        )
        assert x_range == [300.0, 700.0]
        # Screen Y runs down: top at the plot's top.
        assert y_range == [450.0, 150.0]
        # The data's own extent is kept for the heatmap grid.
        assert extent == [100.0, 1100.0, 200.0, 400.0]

    def test_one_axis_set_leaves_the_other_to_the_crop(self):
        auto = compute_axis_ranges(2560, 1440, (_FIX, "x", "y"))
        x_only = compute_axis_ranges(2560, 1440, (_FIX, "x", "y"), x_limits=(0.0, 50.0))
        assert x_only[0] == [0.0, 50.0]
        assert x_only[1] == auto[1]

    def test_limits_apply_with_no_data(self):
        x_range, y_range, *_ = compute_axis_ranges(
            800, 600, x_limits=(10.0, 20.0), y_limits=(30.0, 40.0)
        )
        assert (x_range, y_range) == ([10.0, 20.0], [40.0, 30.0])


@pytest.fixture(scope="module")
def sample():
    data = api.load_sample_data()
    pid, tid = api.list_trials(data.words, data.fixations).iloc[0]
    return data.words, data.fixations, pid, tid


def test_every_builder_takes_them_and_defaults_to_auto(sample):
    words, fixations, pid, tid = sample
    for kind in ("static", "animation", "comparison"):
        assert api.figure_options(kind)["x_range"] is None
        assert api.figure_options(kind)["y_range"] is None
    limits = {"x_range": (900, 100), "y_range": (50, 400)}
    static = api.plot_scanpath(words, fixations, pid, tid, **limits)
    replay = api.animate_scanpath(words, fixations, pid, tid, **limits)
    compared = api.compare_scanpaths(words, fixations, (pid, tid), (pid, tid), **limits)
    for fig in (static, replay, compared):
        # Given in either order, drawn low to high; Y from the top down.
        assert tuple(fig.layout.xaxis.range) == (100.0, 900.0)
        assert tuple(fig.layout.yaxis.range) == (400.0, 50.0)


@pytest.mark.parametrize(
    "value", [(1, 1), (0, float("inf")), ("a", 3), (1, 2, 3), 5, "0,10"]
)
def test_a_pair_that_is_no_range_is_refused(sample, value):
    words, fixations, pid, tid = sample
    with pytest.raises(ValueError, match="x_range"):
        api.plot_scanpath(words, fixations, pid, tid, x_range=value)


def test_the_cli_flags_reach_the_builder(monkeypatch, tmp_path):
    captured: list[dict] = []

    def fake_plot(*args, **kwargs):
        captured.append(kwargs)
        return go.Figure()

    monkeypatch.setattr(api, "plot_scanpath", fake_plot)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **kwargs: Path(path))
    cli.main(
        [
            "render",
            "--sample",
            "--x-range",
            "100",
            "900",
            "--y-range",
            "50",
            "400",
            "-o",
            str(tmp_path / "a.html"),
        ]
    )
    assert captured[0]["x_range"] == (100.0, 900.0)
    assert captured[0]["y_range"] == (50.0, 400.0)


def _link_app():
    import streamlit as st

    from scanpath_studio.ui.url_state import apply_url_preset

    apply_url_preset()
    st.session_state["_limits"] = (
        st.session_state.get("global_x_range"),
        st.session_state.get("global_y_range"),
    )


def _share_app():
    import streamlit as st

    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.url_state import _build_share_query

    st.session_state["global_x_range"] = (100.0, 900.0)
    st.session_state["_query"], _ = _build_share_query(DEMO_CHOICE)


def test_the_link_carries_them_both_ways():
    linked = AppTest.from_function(_link_app)
    linked.query_params["x_range"] = "900,100"
    linked.run(timeout=30)
    assert not linked.exception, linked.exception
    assert linked.session_state["_limits"] == ((100.0, 900.0), None)

    shared = AppTest.from_function(_share_app).run(timeout=30)
    assert not shared.exception, shared.exception
    params = parse_qs(shared.session_state["_query"])
    assert params["x_range"] == ["100.0,900.0"]
    # An Auto axis writes nothing.
    assert "y_range" not in params


def _figure_settings_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.figures.rail_settings import build_figure_settings
    from scanpath_studio.ui.controls import _collect_viz_settings

    fixations = pd.DataFrame({"x": [1.0], "y": [2.0], "duration_ms": [100.0]})
    out = []
    for stored in (None, (100.0, 900.0), (5.0, 5.0)):
        st.session_state.pop("global_x_range", None)
        if stored is not None:
            st.session_state["global_x_range"] = stored
        viz = _collect_viz_settings(fixations, None, highlight_options=[])
        out.append(build_figure_settings(viz, effective_show_raw_gaze=False)["x_range"])
    st.session_state["_limits"] = out


def test_the_app_hands_the_figure_limits_only_when_set():
    at = AppTest.from_function(_figure_settings_app).run(timeout=30)
    assert not at.exception, at.exception
    # Auto → None; a range → that range; a range with no width → Auto.
    assert at.session_state["_limits"] == [None, (100.0, 900.0), None]


@pytest.mark.timeout(180)
def test_the_screen_menu_draws_an_auto_row_per_axis():
    from tests.conftest import APP_SCRIPT

    at = AppTest.from_file(APP_SCRIPT)
    at.query_params["ui"] = "full"
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.session_state["global_y_range"] = (100.0, 300.0)
    at.run(timeout=60)
    assert not at.exception, at.exception
    autos = {w.key: w.value for w in at.checkbox if w.key and "_range_auto" in w.key}
    # The chart axes' own Auto rows (`_chart_x_range_auto…`) are not these.
    x_auto = next(value for key, value in autos.items() if key.startswith("_x_range"))
    y_auto = next(value for key, value in autos.items() if key.startswith("_y_range"))
    assert x_auto is True
    assert y_auto is False


def test_the_caption_names_the_range_shown():
    from scanpath_studio.ui import tabs

    note = tabs._full_screen_note(
        {"fit_to_monitor": True, "x_range": (100.0, 900.0)}, 2560, 1440
    )
    assert "X 100–900 px" in note and "2560×1440" in note and "Y" not in note


@pytest.mark.parametrize("key", ["global_x_range", "global_y_range"])
def test_a_link_range_with_no_width_is_refused(key):
    from scanpath_studio.figures.settings_kinds import read_text

    assert read_text(key, "900,100") == (100.0, 900.0)
    with pytest.raises(ValueError, match="two different ends"):
        read_text(key, "5,5")
