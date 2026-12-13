"""The whole Scanpath View in each mode, the way the app draws it.

Each case boots the app on the bundled demo, switches the view into one mode
or layout, and runs it again: the figure, its panels, the rail and every
subtab are drawn by `tabs.render_single_trial_tab`, and none may raise. With
``SCANPATH_SNAPSHOT`` set, each case writes its rendered tree
(`tests/element_tree.py`), so a change that only moves code in the view can be
checked against main's.
"""

from __future__ import annotations

import pytest

from tests.conftest import APP_SCRIPT
from tests.element_tree import snapshot, write_snapshot

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

COMPARE = {"single_compare_toggle": True}
REPLAY = {"single_animate": True}
#: A's and B's fixation windows, narrowed as a user's drag leaves them.
WINDOW_A = {"single_fix_range": (30, 60), "single_fix_range_user_set": True}
WINDOW_B = {
    "single_compare_fix_range": (40, 70),
    "single_compare_fix_range_user_set": True,
}

#: Session values each case sets after the first run, in Full mode.
CASES: dict[str, dict] = {
    "static": {},
    "static_essentials": {"ui_mode": "essentials"},
    "raw_gaze": {"global_show_raw_gaze": True},
    "heatmap_window": {"global_show_heatmap": True, **WINDOW_A},
    "chart_axes": {"global_x_field": "order_in_trial", "global_y_field": "duration_ms"},
    "drift_correction": {"global_drift_correction": "Chain"},
    "comparison": COMPARE,
    "comparison_side_by_side": {**COMPARE, "single_compare_layout": "Side by side"},
    "comparison_stacked_raw": {
        **COMPARE,
        "single_compare_layout": "Stacked",
        "global_show_raw_gaze": True,
    },
    "comparison_four": {**COMPARE, "single_compare_extra_count": 2},
    "comparison_chart": {
        **COMPARE,
        "global_x_field": "order_in_trial",
        "global_y_field": "duration_ms",
    },
    "replay": REPLAY,
    "replay_raw_gaze": {**REPLAY, "global_show_raw_gaze": True},
    "co_replay": {**COMPARE, **REPLAY},
    "comparison_windows": {**COMPARE, **WINDOW_A, **WINDOW_B},
    "co_replay_windows_raw_gaze": {
        **COMPARE,
        **REPLAY,
        **WINDOW_A,
        **WINDOW_B,
        "global_show_raw_gaze": True,
    },
}


def _view(name: str) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    at.session_state["ui_mode"] = "full"
    for key, value in CASES[name].items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.mark.parametrize("name", list(CASES))
def test_the_view_draws_in_every_mode(name):
    at = _view(name)
    # A window the case narrows is the one the view drew with.
    for key in ("single_fix_range", "single_compare_fix_range"):
        if key in CASES[name]:
            assert tuple(at.session_state[key]) == CASES[name][key]
    write_snapshot(f"view-{name}", snapshot(at))
