"""Compare's scanpaths C and D in the app: the slots, the link, the figure,
the replay, the settings file and the snippet."""

from __future__ import annotations

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio import plot_config, tabs, url_state
from scanpath_studio.code_snippet import SNIPPET_STATE_KEY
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
    assert [(e["participant_id"], e["trial_id"], e["screen_id"]) for e in extras] == [
        (*C, "Paragraph"),
        (*D, "Paragraph"),
    ]
    compare = at.session_state[SNIPPET_STATE_KEY].compare
    assert compare.extras == ((*C, "Paragraph"), (*D, "Paragraph"))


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
    from scanpath_studio.view_request import CompareTarget, Mode, ViewRequest

    extras = [
        {"participant_id": C[0], "trial_id": C[1], "source": None, "screen_id": "P"},
        {"participant_id": D[0], "trial_id": D[1], "source": None, "screen_id": None},
    ]
    view = ViewRequest(
        mode=Mode.COMPARISON,
        participant=A[0],
        trial=A[1],
        compare=CompareTarget(participant=B[0], trial=B[1]),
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
    assert selection["compare_extras"] == extras

    state: dict = {}
    monkeypatch.setattr(url_state.st, "session_state", state)
    combos = pd.DataFrame([A, B, C, D], columns=["participant_id", "trial_id"])
    skipped: list[str] = []
    url_state._restore_compare_extras(selection, combos, state.__setitem__, skipped)
    assert skipped == []
    assert state[COMPARE_EXTRA_COUNT] == 2
    assert url_state.parse_compare_value(state[compare_extra_key(2, "trial")]) == C
    assert state[compare_extra_key(2, "screen_id")] == "P"
    assert compare_extra_key(3, "screen_id") not in state


def test_a_settings_file_stops_at_a_reading_it_cannot_name(monkeypatch):
    state: dict = {compare_extra_key(3, "trial"): "stale"}
    monkeypatch.setattr(url_state.st, "session_state", state)
    combos = pd.DataFrame([A, B, C], columns=["participant_id", "trial_id"])
    selection = {
        "compare_extras": [
            {"participant_id": "nobody", "trial_id": "t"},
            {"participant_id": C[0], "trial_id": C[1]},
        ]
    }
    skipped: list[str] = []
    url_state._restore_compare_extras(selection, combos, state.__setitem__, skipped)
    assert state[COMPARE_EXTRA_COUNT] == 0
    assert compare_extra_key(3, "trial") not in state
    assert [note.split(" (")[0] for note in skipped] == ["scanpath C"]


@pytest.mark.parametrize("palette", ["Print / grayscale"])
def test_the_snippet_names_the_palette_c_and_d_wear(palette):
    from scanpath_studio import code_snippet as cs
    from scanpath_studio.view_request import CompareTarget, Mode, ViewRequest

    view = ViewRequest(
        mode=Mode.COMPARISON,
        participant=A[0],
        trial=A[1],
        compare=CompareTarget(
            participant=B[0], trial=B[1], extras=((*C, None),), palette=palette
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
    assert [(e["participant_id"], e["trial_id"]) for e in extras] == [D]
