"""Visiting the app's views leaves every saved setting as it was.

`test_widget_value_sync` reads the source for native widgets bound to a saved
key, but a key computed at run time, a panel drawn only on one view and a
choice an export reads are seen only by running the app. This opens a link
that moves every linkable setting off its default, walks every Scanpath
subtab, every top-level view and every Data page section, in both layouts,
and checks two things on each run: no rendered native widget holds a saved
key itself, and at the end every setting the link restored still holds the
value it restored.
"""

from __future__ import annotations

from urllib.parse import parse_qs

import pytest

from tests.conftest import (
    APP_SCRIPT,
    NAV_KEY,
    SUBTAB_ANNOTATIONS,
    SUBTAB_COMPARISONS,
    SUBTAB_EXPORT,
    SUBTAB_KEY,
    SUBTAB_SHARE,
    page_nodes,
    pin_data_view,
    pin_view,
    saved_keys,
)
from tests.wire_golden import (
    differences,
    maximal_link_state,
    settings_keys,
    snapshot,
    write_link,
)

streamlit_testing = pytest.importorskip("streamlit.testing.v1")

pytestmark = pytest.mark.timeout(900)

_SCANPATH = "Scanpath Visualization"
_CORPUS = "Corpus Analysis"
_SUBTABS = (SUBTAB_ANNOTATIONS, SUBTAB_COMPARISONS, SUBTAB_EXPORT, SUBTAB_SHARE)
_DATA_SECTIONS = ("Current dataset", "Dataset library", "Saved work")


def _widgets_on_saved_keys(at) -> set[str]:
    """Saved keys that a rendered native widget holds as its own key."""
    from streamlit.testing.v1.element_tree import Widget

    saved = saved_keys()
    return {
        node.key
        for node, _ in page_nodes(at._tree)
        if isinstance(node, Widget) and node.key in saved
    }


def _settings(at) -> dict:
    return snapshot(
        {
            key: at.session_state[key]
            for key in settings_keys()
            if key in at.session_state
        }
    )


@pytest.mark.parametrize("ui", ["full", "essentials"])
def test_visiting_every_view_keeps_the_settings_a_link_restored(ui):
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["ui"] = ui
    query = write_link(maximal_link_state())
    for key, values in parse_qs(query, keep_blank_values=True).items():
        at.query_params[key] = values[0]
    bound: dict[str, set[str]] = {}

    def run(step: str) -> None:
        at.run()
        assert not at.exception, f"{step}: {at.exception}"
        if keys := _widgets_on_saved_keys(at):
            bound[step] = keys

    run("opened")
    run("rerun")
    restored = _settings(at)
    for subtab in _SUBTABS:
        at.session_state[SUBTAB_KEY] = subtab
        run(subtab)
    # Each view twice: the first run prunes what the view does not draw, the
    # second is the one that would seed a default over the gap.
    for _ in range(2):
        pin_view(at, _CORPUS)
        run(_CORPUS)
    for section in _DATA_SECTIONS:
        for _ in range(2):
            pin_data_view(at, section=section)
            run(section)
    pin_view(at, _SCANPATH)
    run(_SCANPATH)
    assert at.session_state[NAV_KEY] == _SCANPATH

    assert not bound, f"Native widgets holding saved keys: {bound}"
    assert not (changed := differences(restored, _settings(at))), changed
