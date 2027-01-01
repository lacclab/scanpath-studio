"""The fixations and words picked by hand: their names, the kept selection, and
the marks the figure, its exports, links and settings files carry on request."""

from __future__ import annotations

from urllib.parse import parse_qsl

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import api
from scanpath_studio.dataio import selection
from scanpath_studio.figures.figure_style import (
    FIXATION_RING_SCALES,
    SELECTED_WORD_STYLES,
)
from scanpath_studio.shared.constants import SUBTAB_EXPORT, SUBTAB_SHARE
from scanpath_studio.shared.session_keys import (
    EXPORT_SELECTION,
    SELECTION_STATE_KEYS,
    SINGLE_DATA_PANEL,
    SINGLE_TRIAL_ID,
)
from scanpath_studio.ui import data_panel
from tests import made_up_study
from tests import wire_golden as g
from tests.conftest import APP_SCRIPT

FIXATIONS, AOIS = data_panel.PANEL_FIXATIONS, data_panel.PANEL_AOIS
SCOPE = ("demo", "p1", "t1", None, None)


@pytest.fixture(scope="module")
def reading():
    return api.load_sample_data()


@pytest.fixture(scope="module")
def one_trial(reading):
    """A one-screen trial's ids and tables."""
    trials = api.list_trials(*reading)
    pid, tid = trials.iloc[0][["participant_id", "unique_trial_id"]]
    return dict(participant=pid, trial=tid, screen="Paragraph")


def _tables(n: int = 6) -> tuple[pd.DataFrame, pd.DataFrame]:
    words = pd.DataFrame(
        {
            "word_id": range(1, 4),
            "text": ["a", "b", "c"],
            "x": [0.0, 10.0, 20.0],
            "y": 0.0,
            "width": 10.0,
            "height": 10.0,
        }
    )
    fixations = pd.DataFrame(
        {
            "order_in_trial": range(1, n + 1),
            "timestamp_ms": [100.0 * i for i in range(n)],
            "duration_ms": 80.0,
            "x": 5.0,
            "y": 5.0,
        }
    )
    return words, fixations


@pytest.fixture
def state(monkeypatch):
    held: dict = {SINGLE_DATA_PANEL: FIXATIONS}
    monkeypatch.setattr(data_panel.st, "session_state", held)
    return held


def _bind(scope=SCOPE, fixations=None):
    words, whole = _tables()
    data_panel.bind_selection(scope, words, whole if fixations is None else fixations)


def _rows(table):
    return data_panel._selected_rows(table, 100)


def _picked(state, option):
    return state.get(SELECTION_STATE_KEYS[option])


def test_a_repeated_name_counts_its_occurrences():
    assert selection.fixation_names(["1:1", "26:1", "26:2"]) == ["1", "26", "26:2"]
    words = pd.DataFrame({"word_id": [1.0, 2.0, 2.0]})
    assert selection.names_of_words(words) == ["1", "2", "2:2"]


def test_opening_a_word_replaces_old_picks_and_uses_the_screens_ids(state):
    words, fixations = _tables()
    words["word_key"] = ["w_9", "w_10", "w_12"]
    words["word_id"] = [9, 10, 12]
    _bind()
    data_panel._select(FIXATIONS, [1])
    _bind()
    data_panel.request_word(SCOPE[:4], 10)
    data_panel.pick_requested_word(SCOPE, words)
    data_panel.bind_selection(SCOPE, words, fixations)
    assert _picked(state, "selected_words") == ["w_10"]
    assert not _picked(state, "selected_fixations")
    assert _rows(AOIS) == [1]
    # The next ordinary selection remains the user's own.
    data_panel._select(AOIS, [2])
    data_panel.bind_selection(SCOPE, words, fixations)
    assert _picked(state, "selected_words") == ["w_12"]


def test_a_word_request_never_spills_onto_another_screen(state, monkeypatch):
    notices = []
    monkeypatch.setattr(data_panel.st, "toast", notices.append)
    data_panel.request_word((*SCOPE[:3], "question"), 2)
    data_panel.pick_requested_word(SCOPE, _tables()[0])
    _bind()
    assert not _picked(state, "selected_words")
    assert notices
    target = (*SCOPE[:3], "question", None)
    data_panel.pick_requested_word(target, _tables()[0])
    _bind(target)
    assert not _picked(state, "selected_words")


def test_a_selection_outlives_its_table_being_switched_or_closed(state):
    _bind()
    data_panel._select(FIXATIONS, [1, 3])
    _bind()
    assert _picked(state, "selected_fixations") == ["2", "4"]
    state[SINGLE_DATA_PANEL] = AOIS
    del state[data_panel.TABLE_KEYS[FIXATIONS]]
    _bind()
    state[SINGLE_DATA_PANEL] = data_panel.PANEL_OFF
    _bind()
    state[SINGLE_DATA_PANEL] = FIXATIONS
    _bind()
    assert _rows(FIXATIONS) == [1, 3]


def test_a_shorter_window_keeps_the_picks_it_does_not_show(state):
    _bind()
    data_panel._select(FIXATIONS, [1, 3])
    _bind()
    _words, whole = _tables()
    _bind((*SCOPE[:4], (3, 6)), whole.iloc[2:])
    assert _rows(FIXATIONS) == [1]
    assert _picked(state, "selected_fixations") == ["2", "4"]
    _bind()
    assert _rows(FIXATIONS) == [1, 3]


def test_a_figure_pick_with_the_panel_closed_adds_to_the_kept_ones(state):
    _bind()
    data_panel._select(FIXATIONS, [1, 3])
    _bind()
    state[SINGLE_DATA_PANEL] = data_panel.PANEL_OFF
    _bind()
    # What the closed figure is told is selected, so a Cmd/Ctrl+click adds to it.
    assert data_panel._kept_rows(FIXATIONS) == [1, 3]
    state[data_panel.LINK_COMPONENT_KEY] = {
        "pick": {"table": FIXATIONS, "rows": [1, 3, 4], "nonce": 1}
    }
    data_panel._on_pick()
    _bind()
    assert _picked(state, "selected_fixations") == ["2", "4", "5"]


def test_a_pick_of_nothing_clears_a_closed_panels_selection(state):
    _bind()
    data_panel._select(FIXATIONS, [1])
    _bind()
    state[SINGLE_DATA_PANEL] = data_panel.PANEL_OFF
    _bind()
    state[data_panel.LINK_COMPONENT_KEY] = {
        "pick": {"table": FIXATIONS, "rows": [], "nonce": 1}
    }
    data_panel._on_pick()
    _bind()
    assert _picked(state, "selected_fixations") == []


def test_unticking_every_row_clears_the_selection(state):
    _bind()
    data_panel._select(FIXATIONS, [1])
    _bind()
    data_panel._select(FIXATIONS, [])
    _bind()
    assert _picked(state, "selected_fixations") == []


@pytest.mark.parametrize(
    "scope", [("demo", "p1", "t2", None, None), ("demo", "p1", "t1", "2", None)]
)
def test_another_trial_or_screen_starts_with_nothing_selected(state, scope):
    _bind()
    data_panel._select(FIXATIONS, [1, 3])
    _bind()
    _bind(scope)
    # An empty selection is written: the browser keeps ticking a table's rows
    # until it is sent others.
    assert state[data_panel.TABLE_KEYS[FIXATIONS]]["selection"]["rows"] == []
    assert not _picked(state, "selected_fixations")


def _selected_traces(fig):
    return [t for t in fig.data if t.name == "Selected"]


def _word_marks(fig, color):
    return [
        s
        for s in fig.layout.shapes
        if s.line.color == color or (s.fillcolor or "").startswith("rgba(18,52,86")
    ]


@pytest.mark.parametrize("symbol", ["circle-open", "triangle-up-open", "x", "star"])
def test_the_figure_marks_the_picked_fixations(reading, one_trial, symbol):
    fig = api.plot_scanpath(
        *reading,
        **one_trial,
        selected_fixations=["15", "16"],
        selected_fixation_symbol=symbol,
        selected_fixation_color="#123456",
    )
    marks = _selected_traces(fig)
    assert marks[-1].marker.color == "#123456"
    assert all(len(mark.x) == 2 for mark in marks)
    markers = next(t for t in fig.data if t.name == "Fixations")
    where = [list(markers.x).index(x) for x in marks[-1].x]
    drawn = [markers.marker.size[i] for i in where]
    if symbol in FIXATION_RING_SCALES:
        # A ring clears the marker it goes round.
        assert all(s > d for s, d in zip(marks[-1].marker.size, drawn, strict=True))
    else:
        assert marks[-1].marker.size == 13
    assert not _selected_traces(api.plot_scanpath(*reading, **one_trial))


@pytest.mark.parametrize("style", SELECTED_WORD_STYLES)
def test_the_figure_marks_the_picked_words(reading, one_trial, style):
    options = dict(
        selected_words=["2"], selected_word_style=style, selected_word_color="#123456"
    )
    fig = api.plot_scanpath(*reading, **one_trial, **options)
    if style != "Mark text":
        assert _word_marks(fig, "#123456")
        return
    colors = [t.textfont.color for t in fig.data if t.textfont.color is not None]
    lists = [list(c) for c in colors if not isinstance(c, str)]
    assert sum(c.count("#123456") for c in lists) == 1
    # With no words drawn, their boxes are outlined.
    hidden = api.plot_scanpath(*reading, **one_trial, **options, show_text=False)
    assert _word_marks(hidden, "#123456")


def test_a_rule_s_ring_goes_round_a_large_fixation(reading, one_trial):
    fig = api.plot_scanpath(
        *reading,
        **one_trial,
        marker_size_range=(40, 60),
        fixation_flags={
            "long": {
                "mode": "Highlight",
                "threshold_ms": 100,
                "symbol": "circle-open",
                "color": "#123456",
            }
        },
    )
    rings = [t for t in fig.data if t.marker.symbol == "circle-open"]
    assert rings and min(rings[0].marker.size) > 40


def test_an_unknown_item_is_refused(reading, one_trial):
    for option in SELECTION_STATE_KEYS:
        with pytest.raises(ValueError, match="'nope', which this reading does not"):
            api.plot_scanpath(*reading, **one_trial, **{option: ["nope"]})


def _link(state):
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.url_state import _build_share_query

    share = {"_share_selection": {"participant_id": "p1", "trial_id": "t1"}}
    with g.fake_streamlit() as fake:
        fake.session_state.update({**state, **share})
        query, _caveats = _build_share_query(DEMO_CHOICE)
    return dict(parse_qsl(query))


def test_a_selection_leaves_the_app_unless_it_is_left_out():
    picked = {key: ["2", "3"] for key in SELECTION_STATE_KEYS.values()}
    assert selection.included_selection(picked) == {
        name: ["2", "3"] for name in SELECTION_STATE_KEYS
    }
    link = _link(picked)
    assert {link[name] for name in SELECTION_STATE_KEYS} == {"2,3"}
    left_out = picked | {EXPORT_SELECTION: False}
    assert selection.included_selection(left_out) == {}
    assert not SELECTION_STATE_KEYS.keys() & _link(left_out).keys()


@pytest.mark.timeout(240)
@pytest.mark.parametrize("subtab", [SUBTAB_EXPORT, SUBTAB_SHARE])
def test_the_selection_is_left_out_where_it_is_exported(subtab):
    """The switch is drawn beside what it changes, and only for a selection."""
    at = _open_link(trial_id="ferry", ui="full")
    at.session_state["single_subtab"] = subtab
    at.run()
    assert not at.exception, at.exception
    assert selection.included_selection(_held(at))
    _tick(at)[0].uncheck().run()
    assert not at.exception, at.exception
    assert not selection.included_selection(_held(at))
    at.button(key="single_next_trial").click().run()
    assert not _tick(at)


def _tick(at) -> list:
    return [box for box in at.checkbox if box.label == "Include the selection"]


def _held(at) -> dict:
    keys = (*SELECTION_STATE_KEYS.values(), EXPORT_SELECTION)
    return {key: at.session_state[key] for key in keys if key in at.session_state}


def _settings_file(trial, **picked):
    from scanpath_studio.figures.plot_config import render_plot_config

    return render_plot_config(
        picked,
        participant=trial["participant"],
        trial=trial["trial"],
        screen_id=trial["screen"],
        canvas_width=2560,
        canvas_height=1440,
        base_font_size=16,
        font_family="monospace",
        x_field="x",
        y_field="y",
    )


def test_a_settings_file_marks_its_own_reading_only(reading, one_trial):
    saved = _settings_file(one_trial, selected_fixations=["15"])
    assert saved["selection"]["selected_fixations"] == ["15"]
    assert _selected_traces(api.figure_from_settings(*reading, saved))
    trials = api.list_trials(*reading)
    other = trials[trials["unique_trial_id"] != one_trial["trial"]].iloc[0]
    fig = api.figure_from_settings(
        *reading,
        saved,
        participant=other["participant_id"],
        trial=other["unique_trial_id"],
        screen="Paragraph",
    )
    assert not _selected_traces(fig)


def test_marked_text_that_is_redacted_is_outlined(reading, one_trial):
    fig = api.plot_scanpath(
        *reading,
        **one_trial,
        redact_text=True,
        highlight_column="is_in_aspan",
        highlight_style="Underline",
        selected_words=["2"],
        selected_word_style="Mark text",
        selected_word_color="#123456",
    )
    assert _word_marks(fig, "#123456")


def test_redaction_keeps_the_marks_of_words_with_text_ids():
    from scanpath_studio.dataio.synthetic import load_synthetic_data
    from scanpath_studio.figures.plots import make_scanpath_figure

    words, fixations = load_synthetic_data()
    words = words.assign(word_key=[f"w_{n}" for n in range(len(words))])
    fig = make_scanpath_figure(
        words,
        fixations,
        settings=dict(
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            redact_text=True,
            selected_words=["w_2"],
            selected_word_color="#123456",
        ),
    )
    assert _word_marks(fig, "#123456")


def test_a_replay_marks_no_picked_word():
    from scanpath_studio.dataio.synthetic import load_synthetic_data
    from scanpath_studio.figures.plots import make_scanpath_animation

    words, fixations = load_synthetic_data()
    sizes = dict(canvas_width=800, canvas_height=600, base_font_size=16)
    picked = dict(selected_words=["1"], selected_word_color="#123456")
    fig = make_scanpath_animation(words, fixations, settings=sizes | picked)
    assert not _word_marks(fig, "#123456")


def _open_link(**params) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    made_up_study.open_in(at)
    link = {"participant": "p01", "selected_fixations": "2,3"}
    for name, value in (link | params).items():
        at.query_params[name] = value
    at.run()
    assert not at.exception, at.exception
    return at


def _marked(at) -> list[str]:
    return selection.included_selection(_held(at)).get("selected_fixations", [])


@pytest.mark.timeout(240)
def test_a_links_selection_stays_with_its_trial():
    at = _open_link(trial_id="ferry")
    assert _marked(at) == ["2", "3"]
    at.button(key="single_next_trial").click().run()
    assert at.session_state[SINGLE_TRIAL_ID] != "ferry"
    # The address bar still names them: no later rerun brings them back.
    at.run()
    assert not _marked(at)


@pytest.mark.timeout(240)
def test_a_link_whose_trial_is_missing_marks_nothing():
    at = _open_link(trial_id="gone")
    at.run()
    assert not _marked(at)


def test_a_link_hidden_by_a_filter_keeps_its_selection_for_the_button(monkeypatch):
    from scanpath_studio.ui import trial_filters_ui, url_state

    picked = SELECTION_STATE_KEYS["selected_fixations"]
    held = {picked: ["2"]}
    monkeypatch.setattr(url_state.st, "session_state", held)
    monkeypatch.setattr(trial_filters_ui, "clear_trial_filters", lambda: None)
    monkeypatch.setattr(url_state, "request_trial", lambda *_args, **_kwargs: None)
    picks = url_state._take_back_linked_picks({"selected_fixations": "2"})
    assert held == {}
    url_state.clear_filters_and_open({"trial_id": "t1", url_state._PICKS: picks})
    assert held == {picked: ["2"]}
