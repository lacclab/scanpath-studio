"""`lazy_streamlit` keeps Streamlit out of an import of the data layer.

`data` decorates its caches with `lazy_streamlit.cache_data`: the real
``st.cache_data`` is built on a function's first call, so importing `data`
imports no Streamlit, and once called the function caches as before.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from scanpath_studio.shared import lazy_streamlit


def test_importing_the_data_layer_imports_no_streamlit():
    code = "import sys, scanpath_studio.dataio.data; print('streamlit' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "False"


def test_a_deferred_cache_caches_once_built():
    calls = []

    @lazy_streamlit.cache_data(show_spinner=False)
    def double(x: int) -> int:
        calls.append(x)
        return 2 * x

    double.clear()  # nothing built yet: a no-op
    assert double.__name__ == "double"
    assert (double(3), double(3)) == (6, 6)
    assert calls == [3]
    double.clear()
    assert double(3) == 6
    assert calls == [3, 3]


def test_a_bare_decorator_and_a_resource_cache_work_too():
    @lazy_streamlit.cache_data
    def one() -> int:
        return 1

    @lazy_streamlit.cache_resource(show_spinner=False)
    def shared() -> list[int]:
        return [1]

    assert one() == 1
    assert shared() is shared()


def test_no_session_state_before_streamlit_is_imported(monkeypatch):
    monkeypatch.delitem(sys.modules, "streamlit", raising=False)
    with pytest.raises(RuntimeError):
        lazy_streamlit.session_state()


def test_session_state_is_streamlits_once_it_is_imported():
    import streamlit as st

    assert lazy_streamlit.session_state() is st.session_state


def test_inspecting_a_deferred_cache_imports_no_streamlit():
    code = (
        "import inspect, sys, scanpath_studio.dataio.data as d; "
        "inspect.signature(d.raw_gaze_trial_keys); hasattr(d.raw_gaze_trial_keys, '__wrapped__'); "
        "print('streamlit' in sys.modules)"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "False"
