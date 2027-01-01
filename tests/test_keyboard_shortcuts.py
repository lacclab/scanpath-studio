"""Help → Keyboard shortcuts, and the page script that handles them."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import streamlit as st
from streamlit.testing.v1 import AppTest
from streamlit.util import calc_hash

from scanpath_studio.ui import app, menu
from tests.conftest import APP_SCRIPT

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "guides" / "scanpath-visualization" / "index.md"


def _pending_dialog() -> None:
    from scanpath_studio.ui import app

    app._show_page_dialog("")


def test_the_help_entry_opens_the_shortcut_table():
    at = AppTest.from_function(_pending_dialog).run()
    with patch.object(st, "session_state", at.session_state):
        menu._arm_help_action("help_shortcuts")
    at.run()
    assert not at.exception
    table = next(md.value for md in at.markdown if md.value.startswith("| Keys |"))
    for keys, action in app.KEYBOARD_SHORTCUTS:
        assert f"| {keys} | {action} |" in table
    assert "Step A and B together" in at.caption[0].value
    assert "Each stops at its first or last trial" in at.caption[0].value
    assert "| ← / → | Previous or next trial" in table
    assert "Replay time" in at.markdown[-2].value
    slider = at.markdown[-1].value
    assert "**← / →**  Pause and step one frame" in slider
    assert "**Home / End**  Jump to the first or last frame" in slider
    assert "**Space**  Play or pause from the current frame" in slider


def test_the_docs_list_every_shortcut_the_app_lists():
    docs = DOCS.read_text("utf-8")
    for _keys, action in (*app.KEYBOARD_SHORTCUTS, *app.REPLAY_SLIDER_SHORTCUTS):
        assert f"| {action} |" in docs, action


def test_a_bookmark_opens_the_shortcuts_over_the_view():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.run()
    # Follow the nav entry, as test_corpus_navigation does.
    at._page_hash = calc_hash("help-shortcuts")
    at.query_params.clear()
    at.run()
    assert not at.exception
    assert any("Undo the last plot change" in m.value for m in at.markdown)
