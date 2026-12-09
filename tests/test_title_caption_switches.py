"""Title and caption each have their own switch, and a link carries each one
on its own."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import APP_SCRIPT


def _open(**params) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["source"] = "demo"
    for key, value in params.items():
        at.query_params[key] = value
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    return at


@pytest.mark.timeout(240)
def test_each_switch_rides_the_link_on_its_own():
    at = _open(show_title="1", title_pattern="T")
    assert at.session_state["global_show_title"] is True
    assert at.session_state["global_show_caption"] is False
