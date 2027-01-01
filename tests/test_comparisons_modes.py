"""The Comparisons and Line assignment subtabs in each mode, as the app draws them.

Each case boots the app, opens one subtab, sets the case's session values and
runs it again, and then once more with ``then`` when a case needs a value the
first run resets (the match pager starts each new match set on page 1). None
may raise. With ``SCANPATH_SNAPSHOT`` set, each case writes its rendered tree
(`tests/element_tree.py`), so a change that only moves code can be checked
against main's.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import pytest

from scanpath_studio.shared.constants import (
    EXPERIMENTAL_ENV_VAR,
    SUBTAB_COMPARISONS,
    SUBTAB_LINE_ASSIGNMENT,
)
from scanpath_studio.shared.session_keys import (
    MULTI_SHOW_SELECTED,
    MULTI_VIEW,
    MULTI_VIEW_OVERLAY,
)
from tests import made_up_study
from tests.conftest import APP_SCRIPT, SUBTAB_KEY, editor_key
from tests.element_tree import snapshot, write_snapshot

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

#: The tiny two-line trial the app offers as a data source in tests.
SYNTHETIC_SOURCE = "Synthetic test trial"
CHART_AXES = {"global_x_field": "order_in_trial", "global_y_field": "duration_ms"}
#: A condition many demo readings share, so the matches fill several pages.
MANY_MATCHES = {"multi_gen_col": "is_correct"}


class Case(NamedTuple):
    subtab: str
    state: dict[str, Any]
    then: dict[str, Any] | None = None
    synthetic: bool = False
    experimental: bool = False


CASES: dict[str, Case] = {
    "grid": Case(SUBTAB_COMPARISONS, {}),
    "grid_three_columns": Case(SUBTAB_COMPARISONS, {"multi_n_cols": 3}),
    "grid_with_selected": Case(SUBTAB_COMPARISONS, {MULTI_SHOW_SELECTED: True}),
    "overlay": Case(SUBTAB_COMPARISONS, {MULTI_VIEW: MULTI_VIEW_OVERLAY}),
    "chart_grid": Case(SUBTAB_COMPARISONS, CHART_AXES),
    "chart_overlay": Case(
        SUBTAB_COMPARISONS, {**CHART_AXES, MULTI_VIEW: MULTI_VIEW_OVERLAY}
    ),
    "same_participant": Case(
        SUBTAB_COMPARISONS, {"multi_gen_col": "@same_participant"}
    ),
    "many_matches": Case(SUBTAB_COMPARISONS, MANY_MATCHES),
    "many_matches_page_two": Case(
        SUBTAB_COMPARISONS, MANY_MATCHES, then={"multi_gen_page": 2}
    ),
    "many_matches_overlay": Case(
        SUBTAB_COMPARISONS, {**MANY_MATCHES, MULTI_VIEW: MULTI_VIEW_OVERLAY}
    ),
    "chips": Case(
        SUBTAB_COMPARISONS,
        {"trial_chip_fields": ["participant_id", "@gaze_sample_count"]},
    ),
    "chips_overlay": Case(
        SUBTAB_COMPARISONS,
        {
            "trial_chip_fields": ["participant_id"],
            MULTI_VIEW: MULTI_VIEW_OVERLAY,
        },
    ),
    "scored": Case(SUBTAB_COMPARISONS, {}, experimental=True),
    "scored_many": Case(SUBTAB_COMPARISONS, MANY_MATCHES, experimental=True),
    "scored_overlay": Case(
        SUBTAB_COMPARISONS, {MULTI_VIEW: MULTI_VIEW_OVERLAY}, experimental=True
    ),
    "synthetic": Case(SUBTAB_COMPARISONS, {}, synthetic=True),
    # Line assignment is offered only with the experimental features on.
    "line_assignment_closed": Case(
        SUBTAB_LINE_ASSIGNMENT, {}, synthetic=True, experimental=True
    ),
    "line_assignment": Case(
        SUBTAB_LINE_ASSIGNMENT,
        {"align_grid_show": True},
        synthetic=True,
        experimental=True,
    ),
    "line_assignment_options": Case(
        SUBTAB_LINE_ASSIGNMENT,
        {
            "align_grid_show": True,
            "align_grid_ncols": 2,
            "align_grid_connectors": True,
        },
        synthetic=True,
        experimental=True,
    ),
    "line_assignment_demo": Case(
        SUBTAB_LINE_ASSIGNMENT, {"align_grid_show": True}, experimental=True
    ),
}


def _subtab(name: str) -> AppTest:
    case = CASES[name]
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    if case.synthetic:
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
    at.run()
    assert not at.exception, at.exception
    at.session_state["ui_mode"] = "full"
    at.session_state[SUBTAB_KEY] = case.subtab
    for key, value in case.state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    if case.then:
        for key, value in case.then.items():
            at.session_state[key] = value
        at.run()
        assert not at.exception, at.exception
    return at


@pytest.mark.parametrize("name", list(CASES))
def test_the_subtab_draws_in_every_mode(name, monkeypatch):
    if CASES[name].experimental:
        monkeypatch.setenv(EXPERIMENTAL_ENV_VAR, "1")
    at = _subtab(name)
    # The subtab the case opened is the one drawn: a subtab the app does not
    # offer falls back to the first.
    assert at.session_state[SUBTAB_KEY] == CASES[name].subtab
    if name == "line_assignment_demo":
        assert any(
            "Attach (nearest line)" in c.value
            and "0 disagreements with nearest line" in c.value
            for c in at.caption
        )
    write_snapshot(f"subtab-{name}", snapshot(at))


def test_line_assignment_preview_counts_every_method(monkeypatch):
    from scanpath_studio.analysis import alignment

    monkeypatch.setenv(EXPERIMENTAL_ENV_VAR, "1")
    at = _subtab("line_assignment_closed")
    assert any(
        f"{len(alignment.ALGORITHMS)} line assignment methods" in c.value
        for c in at.caption
    )
    assert not any(s.key == "align_grid_ncols" for s in at.slider)


def test_single_line_shows_only_the_uncorrected_reading(monkeypatch):
    from scanpath_studio.ui import comparisons_tab

    monkeypatch.setenv(EXPERIMENTAL_ENV_VAR, "1")
    rendered = []
    monkeypatch.setattr(
        comparisons_tab,
        "render_true_scale_chart",
        lambda fig, *, key, **kw: rendered.append(key),
    )
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params.update(
        source="demo",
        participant="l37_273",
        trial_id="2_2_1_Adv",
        screen="Title",
        ui="full",
    )
    at.run()
    at.session_state[SUBTAB_KEY] = SUBTAB_LINE_ASSIGNMENT
    at.session_state["align_grid_show"] = True
    at.session_state["align_grid_ncols"] = 3
    at.run()
    assert not at.exception, at.exception
    assert any("at least two text lines" in i.value for i in at.info)
    assert at.slider(key="align_grid_ncols").disabled
    assert at.checkbox(key="align_grid_connectors").disabled
    assert not any("Vertical shifts" in m.value for m in at.markdown)
    assert [k for k in rendered if k.startswith("align_")] == [
        "align_Original_uncorrected"
    ]
    at.selectbox(key=editor_key(at, "single_screen_id")).set_value("Paragraph").run()
    assert not at.exception, at.exception
    columns = at.slider(key="align_grid_ncols")
    assert columns.value == 3 and not columns.disabled


def test_grid_cells_take_the_height_of_the_cropped_panels(monkeypatch):
    """An axis range that crops each panel to the text block shortens the
    grid's cells to match, so no band of the full screen's height is left
    under each row."""
    from scanpath_studio.ui import comparisons_tab

    caps: dict[str, list[int]] = {}

    def record(fig, *, key, max_height=None, **_kwargs):
        caps.setdefault(key, []).append(max_height)

    monkeypatch.setattr(comparisons_tab, "render_true_scale_chart", record)
    for crop in ({}, {"y_range": "190,560", "x_range": "200,1720"}):
        at = AppTest.from_file(APP_SCRIPT, default_timeout=240)
        made_up_study.open_in(at)
        for param, value in {
            "participant": "p04",
            "trial_id": "bees",
            "screen": "passage",
            "match": "same_text",
            **crop,
        }.items():
            at.query_params[param] = value
        at.run()
        assert not at.exception, [e.value for e in at.exception]
    full, cropped = caps["multi_gen_0"][0], caps["multi_gen_0"][-1]
    # Two panels to a row, 600 px each: the passage screen is 16:9, the crop
    # 1520 × 370 of it, about 146 px tall at 600 px wide.
    assert full == 600 * 9 // 16 + 24
    assert cropped < 600 * 370 / 1520 + 24 + 60
    assert cropped < full * 0.6


def _drawn_panels(monkeypatch, **query: str) -> tuple[AppTest, list[tuple[str, str]]]:
    """The app on a Comparisons link, and each panel it draws, in order: its
    caption's name and its key."""
    from scanpath_studio.ui import comparisons_tab

    drawn: list[tuple[str, str]] = []
    said: list[str] = []
    caption = comparisons_tab.st.caption

    def record_caption(body, **kwargs):
        said.append(str(body))
        return caption(body, **kwargs)

    def record(_fig, *, key, **_kwargs):
        drawn.append((said[-1].strip("*"), key))

    monkeypatch.setattr(comparisons_tab.st, "caption", record_caption)
    monkeypatch.setattr(comparisons_tab, "render_true_scale_chart", record)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=240)
    made_up_study.open_in(at)
    for param, value in {
        "participant": "p04",
        "trial_id": "bees",
        "screen": "passage",
        "match": "same_text",
        **query,
    }.items():
        at.query_params[param] = value
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at, drawn


def test_the_selected_trial_joins_the_grid_as_its_first_panel(monkeypatch):
    """Off, the grid is the matches alone. On, the selected trial comes first,
    marked as in the table, and every match keeps its place and key."""
    _, matches = _drawn_panels(monkeypatch)
    assert matches
    assert all("(selected)" not in name for name, _ in matches)
    _, shown = _drawn_panels(monkeypatch, match_selected="1")
    assert shown == [("p04 (selected)", "multi_gen_selected"), *matches]


def test_the_overlay_draws_the_selected_trial_once(monkeypatch):
    """The overlay always holds the selected trial, so the tick is grey there
    and adds no panel."""
    at, drawn = _drawn_panels(monkeypatch, match_selected="1", match_view="overlay")
    assert [key for _, key in drawn] == ["multi_overlay"]
    tick = next(c for c in at.checkbox if c.label == "Show selected trial")
    assert tick.disabled and tick.value


def test_the_tick_works_on_the_grid_a_refused_overlay_falls_back_to(monkeypatch):
    """Readings of other texts can't be overlaid on the screen, so the grid
    stands in for the overlay, and the tick has its effect there."""
    at, drawn = _drawn_panels(
        monkeypatch,
        match="same_participant",
        match_view="overlay",
        match_selected="1",
    )
    keys = [key for _, key in drawn]
    assert keys[0] == "multi_gen_selected"
    assert "multi_gen_0" in keys and "multi_overlay" not in keys
    tick = next(c for c in at.checkbox if c.label == "Show selected trial")
    assert not tick.disabled


def test_a_panel_s_cap_follows_its_own_aspect():
    """A short panel (one line of text under Crop to data) gets a short cap,
    a tall one a tall cap; the grid gives each row its tallest panel's."""
    import plotly.graph_objects as go

    from scanpath_studio.ui import comparisons_tab

    short = go.Figure(layout={"width": 960, "height": 80})
    tall = go.Figure(layout={"width": 960, "height": 400})
    assert comparisons_tab._panel_height(short, 600) == 50 + 24
    assert comparisons_tab._panel_height(tall, 600) == 250 + 24
    # Never sized past the figure's own width, which a capped panel keeps.
    assert comparisons_tab._panel_height(tall, 1200) == 400 + 24


def test_line_assignment_needs_a_fixation_with_both_coordinates(monkeypatch):
    monkeypatch.setenv(EXPERIMENTAL_ENV_VAR, "1")

    def draw():
        import pandas as pd

        from scanpath_studio.ui.comparisons_tab import (
            PanelScreen,
            render_alignment_comparison_tab,
        )

        render_alignment_comparison_tab(
            pd.DataFrame(
                {"x": [10, 10], "y": [10, 90], "width": [20, 20], "height": [15, 15]}
            ),
            pd.DataFrame({"x": [1.0, float("nan")], "y": [float("nan"), 2.0]}),
            screen=PanelScreen(800, 600, 14, "Arial"),
            viz_settings={},
        )

    at = AppTest.from_function(draw).run()
    assert not at.exception, at.exception
    assert any("both X and Y" in message.value for message in at.info)
    assert not at.toggle
