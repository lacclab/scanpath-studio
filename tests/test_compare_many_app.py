"""Compare's scanpaths C and D in the app: the slots, the link, the figure,
the replay, the settings file and the snippet."""

from __future__ import annotations

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import plot_config, tabs, url_state
from scanpath_studio.code_snippet import SNIPPET_STATE_KEY
from scanpath_studio.compared_readings import ComparedReading, read_compared
from scanpath_studio.session_keys import (
    COMPARE_EXTRA_COUNT,
    compare_extra_key,
)
from tests.conftest import APP_SCRIPT

A = ("l37_273", "l37_273_2_1_1_Ele")
B = ("l7_183", "l7_183_2_1_1_Ele")
C = ("l37_273", "l37_273_2_1_2_Ele")
D = ("l7_183", "l7_183_2_1_2_Ele")

FOUR = {
    "source": "demo",
    "participant": A[0],
    "trial_id": A[1],
    "screen": "Paragraph",
    "compare": ":".join(B),
    "cmp_screen": "Paragraph",
    "compare2": ":".join(C),
    "cmp2_screen": "Paragraph",
    "compare3": ":".join(D),
    "cmp3_screen": "Paragraph",
}


def _open(query: dict[str, str]) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=240)
    for key, value in query.items():
        at.query_params[key] = value
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_a_link_draws_c_and_d_in_the_comparison(monkeypatch):
    calls = []
    real = tabs.make_comparison_figure
    monkeypatch.setattr(
        tabs,
        "make_comparison_figure",
        lambda *a, **k: calls.append(k.get("extra_trials")) or real(*a, **k),
    )
    tabs._cached_comparison_figure.clear()
    at = _open(FOUR)
    assert at.session_state[COMPARE_EXTRA_COUNT] == 2
    assert [tuple(trial) for trial in calls[-1]] == [C, D]
    extras = at.session_state["_share_selection"]["compare_extras"]
    assert [(*e.ids, e.screen, e.slot) for e in extras] == [
        (*C, "Paragraph", 2),
        (*D, "Paragraph", 3),
    ]
    compare = at.session_state[SNIPPET_STATE_KEY].compare
    assert [(*e.ids, e.screen) for e in compare.extras] == [
        (*C, "Paragraph"),
        (*D, "Paragraph"),
    ]


def test_the_co_animation_replays_c_and_d(monkeypatch):
    calls = []
    real = tabs.build_scanpath_replay
    monkeypatch.setattr(
        tabs,
        "build_scanpath_replay",
        lambda *a, **k: calls.append(k) or real(*a, **k),
    )
    tabs._cached_scanpath_animation.clear()
    _open({**FOUR, "tab": "animation"})
    (kwargs,) = calls
    assert len(kwargs["fixations_extra"]) == 2
    assert len(kwargs["settings"].labels_extra) == 2
    assert len(kwargs["settings"].styles_extra) == 2


def test_add_and_remove_a_slot():
    query = {key: value for key, value in FOUR.items() if "2" not in key}
    query = {key: value for key, value in query.items() if "3" not in key}
    at = _open(query)
    at.button(key="compare_extra_add").click().run()
    assert at.session_state[COMPARE_EXTRA_COUNT] == 1
    assert at.session_state[compare_extra_key(2, "trial")]
    assert len(at.session_state["_share_selection"]["compare_extras"]) == 1
    at.button(key="compare_extra_remove_2").click().run()
    assert at.session_state[COMPARE_EXTRA_COUNT] == 0
    assert "compare_extras" not in at.session_state["_share_selection"]


def test_the_settings_file_keeps_c_and_d(monkeypatch):
    from scanpath_studio.view_request import Comparison, Mode, ViewRequest

    extras = [ComparedReading(*C, "P", slot=2), ComparedReading(*D, slot=3)]
    view = ViewRequest(
        mode=Mode.COMPARISON,
        participant=A[0],
        trial=A[1],
        compare=Comparison(b=ComparedReading(participant=B[0], trial=B[1])),
    )
    document = plot_config._view_document(
        view,
        {},
        data_source=None,
        app_version="0",
        comparison={"participant_id": B[0], "trial_id": B[1]},
        comparison_extras=extras,
        compare_styles=None,
    )
    selection = document["selection"]
    assert selection["compared"][1:] == [
        {
            "participant_id": C[0],
            "trial_id": C[1],
            "source": None,
            "screen_id": "P",
            "fixation_window": None,
        },
        {
            "participant_id": D[0],
            "trial_id": D[1],
            "source": None,
            "screen_id": None,
            "fixation_window": None,
        },
    ]
    readings = read_compared(selection)

    state: dict = {}
    monkeypatch.setattr(url_state.st, "session_state", state)
    combos = pd.DataFrame([A, B, C, D], columns=["participant_id", "trial_id"])
    skipped: list[str] = []
    url_state._restore_compare_extras(readings[1:], combos, state.__setitem__, skipped)
    assert skipped == []
    assert state[COMPARE_EXTRA_COUNT] == 2
    assert url_state.parse_compare_value(state[compare_extra_key(2, "trial")]) == C
    assert state[compare_extra_key(2, "screen_id")] == "P"
    assert compare_extra_key(3, "screen_id") not in state


def test_a_settings_file_stops_at_a_reading_it_cannot_name(monkeypatch):
    state: dict = {compare_extra_key(3, "trial"): "stale"}
    monkeypatch.setattr(url_state.st, "session_state", state)
    combos = pd.DataFrame([A, B, C], columns=["participant_id", "trial_id"])
    extras = [ComparedReading("nobody", "t", slot=2), ComparedReading(*C, slot=3)]
    skipped: list[str] = []
    url_state._restore_compare_extras(extras, combos, state.__setitem__, skipped)
    assert state[COMPARE_EXTRA_COUNT] == 0
    assert compare_extra_key(3, "trial") not in state
    assert [note.split(" (")[0] for note in skipped] == ["scanpath C"]


@pytest.mark.parametrize("palette", ["Print / grayscale"])
def test_the_snippet_names_the_palette_c_and_d_wear(palette):
    from scanpath_studio import code_snippet as cs
    from scanpath_studio.view_request import Comparison, Mode, ViewRequest

    view = ViewRequest(
        mode=Mode.COMPARISON,
        participant=A[0],
        trial=A[1],
        compare=Comparison(
            b=ComparedReading(participant=B[0], trial=B[1]),
            extras=(ComparedReading(*C, slot=2),),
            palette=palette,
        ),
    )
    demo = cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Bundled demo")
    assert "palette='Print / grayscale'" in cs.python_snippet(demo, view)
    assert "--palette print" in cs.cli_snippet(demo, view)[0]


def test_a_slot_keeps_its_reading_while_compare_is_off():
    at = _open(FOUR)
    at.session_state[compare_extra_key(2, "trial")] = ":".join(D)
    at.run()
    at.session_state["single_compare_toggle"] = False
    at.run()
    at.session_state["single_compare_toggle"] = True
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert (
        url_state.parse_compare_value(at.session_state[compare_extra_key(2, "trial")])
        == D
    )


def test_a_link_without_c_and_d_leaves_no_room_for_cached_ones(monkeypatch):
    state: dict = {}
    monkeypatch.setattr(url_state.st, "session_state", state)
    url_state._seed_linked_extras({"compare": ":".join(B)})
    assert state[COMPARE_EXTRA_COUNT] == 0
    # What the recovery cache would restore with `setdefault` stays out.
    state.setdefault(compare_extra_key(2, "trial"), ":".join(C))
    assert state[compare_extra_key(2, "trial")] is None


def test_a_slot_from_a_dataset_not_set_up_draws_nothing(monkeypatch):
    monkeypatch.setattr(
        tabs,
        "_compare_source_choices",
        lambda: (
            [tabs.THIS_DATASET, "Elsewhere"],
            {tabs.THIS_DATASET: True, "Elsewhere": False},
            {"Elsewhere": "Elsewhere isn't set up."},
        ),
    )
    at = _open(FOUR)
    at.session_state[compare_extra_key(2, "dataset")] = "Elsewhere"
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("isn't set up" in c.value for c in at.caption)
    extras = at.session_state["_share_selection"]["compare_extras"]
    assert [(e.ids, e.slot) for e in extras] == [(D, 3)]


def test_c_and_d_wear_their_own_styles_and_names(monkeypatch):
    """A link's ``cmp_c_*`` / ``cmp_d_*`` restyle C and D in the figure, the
    replay and the snippet, and their label patterns name them."""
    calls = []
    real = tabs.make_comparison_figure
    monkeypatch.setattr(
        tabs,
        "make_comparison_figure",
        lambda *a, **k: calls.append(k["settings"]) or real(*a, **k),
    )
    tabs._cached_comparison_figure.clear()
    at = _open(
        {
            **FOUR,
            "cmp_c_fix_color": "#112233",
            "cmp_c_saccade_style": "Dashed",
            "cmp_c_label_pattern": "Third {trial_id}",
            "cmp_d_opacity": "0.25",
        }
    )
    settings = calls[-1]
    style_c, style_d = settings.styles_extra
    assert style_c["fix_color"] == "#112233"
    assert style_c["saccade_style"] == "dash"
    assert style_d["opacity"] == 0.25
    assert settings.trial_labels[2] == f"Third {C[1]}"

    state = at.session_state[SNIPPET_STATE_KEY]
    assert state.compare.extras[0].style["fix_color"] == "#112233"
    assert state.compare.extras[0].label == f"Third {C[1]}"
    from scanpath_studio import code_snippet as cs

    demo = cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Bundled demo")
    python = cs.python_snippet(demo, state)
    assert "'fix_color': '#112233'" in python
    assert "'opacity': 0.25" in python
    argv = cs.cli_snippet(demo, state)[0]
    assert "--style-c" in argv and "fix_color=#112233" in argv
    assert "--style-d opacity=0.25" in argv

    # The link carries them beside `compare2` / `compare3`.
    from urllib.parse import parse_qs

    query = parse_qs(at.session_state["_share_query_current"][0])
    assert query["cmp_c_fix_color"] == ["#112233"]
    assert query["cmp_d_opacity"] == ["0.25"]


def test_the_replay_wears_c_and_ds_styles(monkeypatch):
    calls = []
    real = tabs.build_scanpath_replay
    monkeypatch.setattr(
        tabs,
        "build_scanpath_replay",
        lambda *a, **k: calls.append(k) or real(*a, **k),
    )
    tabs._cached_scanpath_animation.clear()
    _open({**FOUR, "tab": "animation", "cmp_d_saccade_color": "#445566"})
    (kwargs,) = calls
    style_c, style_d = kwargs["settings"].styles_extra
    assert style_d["saccade_color"] == "#445566"
    # The replay draws no word boxes or heatmap of its own per reading.
    assert "box_color" not in style_c


def test_a_new_c_starts_in_the_palettes_colours():
    """C and D are seeded from the palette in use, as A and B are when it is
    picked, so adding C under Print draws it grey."""
    from scanpath_studio.figure_style import comparison_palette_style

    query = {key: value for key, value in FOUR.items() if "2" not in key}
    query = {key: value for key, value in query.items() if "3" not in key}
    at = _open({**query, "palette": "Print / grayscale"})
    at.button(key="compare_extra_add").click().run()
    assert (
        at.session_state["cmp2_fix_color"]
        == comparison_palette_style("Print / grayscale", 2)["fix_color"]
    )


def test_c_and_d_have_their_own_filters_and_window(monkeypatch):
    """C's flags, saccade types and window ride its own keys: they reach the
    figure, the copied code and the link, and leave A, B and D alone."""
    calls = []
    real = tabs.make_comparison_figure
    monkeypatch.setattr(
        tabs,
        "make_comparison_figure",
        lambda *a, **k: calls.append((a, k)) or real(*a, **k),
    )
    tabs._cached_comparison_figure.clear()
    # A screen's indices continue its trial's, so the window starts at C's.
    first = _open(FOUR).session_state["_share_selection"]["compare_extras"][0]
    lo = first.full_window[0] + 1
    window = (lo, lo + 2)
    at = _open(
        {
            **FOUR,
            "cmp_c_fixclass_short_mode": "Hide",
            "cmp_c_saccade_classes": "regression",
            "fix_index_range_c": f"{window[0]},{window[1]}",
        }
    )
    args, kwargs = calls[-1]
    style_c, style_d = kwargs["settings"].styles_extra
    assert style_c["fixation_flags"]["short"]["mode"] == "Hide"
    assert style_c["saccade_classes"] == ["regression"]
    assert style_d["fixation_flags"]["short"]["mode"] == "Off"
    fixations = args[1]
    drawn_c = fixations[
        (fixations["participant_id"].astype(str) == C[0])
        & (fixations["trial_id"].astype(str) == C[1])
    ]
    assert sorted(drawn_c["order_in_trial"].astype(int)) == list(
        range(window[0], window[1] + 1)
    )

    state = at.session_state[SNIPPET_STATE_KEY]
    assert [extra.window for extra in state.compare.extras] == [window, None]
    from scanpath_studio import code_snippet as cs

    demo = cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Bundled demo")
    assert f"fix_index_range={window}" in cs.python_snippet(demo, state)
    argv = cs.cli_snippet(demo, state)[0]
    assert f"--fix-index-range-c {window[0]}:{window[1]}" in argv
    assert "--saccade-classes-c regression" in argv
    assert "--fixation-flags-c" in argv
    from urllib.parse import parse_qs

    query = parse_qs(at.session_state["_share_query_current"][0])
    assert query["fix_index_range_c"] == [f"{window[0]},{window[1]}"]
    assert query["cmp_c_fixclass_short_mode"] == ["Hide"]
    assert "fix_index_range_d" not in query


def test_the_replay_takes_c_and_ds_flags(monkeypatch):
    calls = []
    real = tabs.build_scanpath_replay
    monkeypatch.setattr(
        tabs,
        "build_scanpath_replay",
        lambda *a, **k: calls.append(k) or real(*a, **k),
    )
    tabs._cached_scanpath_animation.clear()
    _open({**FOUR, "tab": "animation", "cmp_d_fixclass_long_mode": "Hide"})
    (kwargs,) = calls
    flags_c, flags_d = kwargs["settings"].fixation_flags_extra
    assert flags_d["long"]["mode"] == "Hide"
    assert flags_c["long"]["mode"] == "Off"


def test_the_settings_file_keeps_c_and_ds_window_and_filters(monkeypatch):
    from scanpath_studio.session_keys import COMPARE_EXTRA_FIX_RANGES

    state: dict = {
        "_share_selection": {
            "compare_extras": [
                ComparedReading(*C, full_window=(1, 9), slot=2),
                ComparedReading(*D, full_window=(1, 9), slot=3),
            ]
        },
        COMPARE_EXTRA_FIX_RANGES[2]: (2, 5),
        f"{COMPARE_EXTRA_FIX_RANGES[2]}_user_set": True,
        # D's slider was never dragged, so its window describes the data.
        COMPARE_EXTRA_FIX_RANGES[3]: (1, 9),
    }
    saved = plot_config._saved_extras(state)
    assert [extra.entry()["fixation_window"] for extra in saved] == [[2, 5], None]


def test_the_settings_file_gives_a_lone_d_its_own_window():
    """With only D drawn, the file's one extra carries D's window, not C's,
    and no ``slot`` bookkeeping."""
    from scanpath_studio.session_keys import COMPARE_EXTRA_FIX_RANGES

    state: dict = {
        "_share_selection": {"compare_extras": [ComparedReading(*D, slot=3)]},
        COMPARE_EXTRA_FIX_RANGES[2]: (2, 5),
        f"{COMPARE_EXTRA_FIX_RANGES[2]}_user_set": True,
        COMPARE_EXTRA_FIX_RANGES[3]: (4, 7),
        f"{COMPARE_EXTRA_FIX_RANGES[3]}_user_set": True,
    }
    (saved,) = plot_config._saved_extras(state)
    assert saved.entry()["fixation_window"] == [4, 7]
    assert "slot" not in saved.entry()


def test_removing_c_moves_ds_own_settings_up():
    at = _open(FOUR)
    at.session_state["cmp3_fix_color"] = "#123456"
    at.session_state["cmp3_fixclass_short_mode"] = "Hide"
    at.run()
    at.button(key="compare_extra_remove_2").click().run()
    assert not at.exception, at.exception
    assert at.session_state[COMPARE_EXTRA_COUNT] == 1
    assert url_state.parse_compare_value(
        at.session_state[compare_extra_key(2, "trial")]
    ) == tuple(D)
    assert at.session_state["cmp2_fix_color"] == "#123456"
    assert at.session_state["cmp2_fixclass_short_mode"] == "Hide"
