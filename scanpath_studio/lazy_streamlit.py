"""Streamlit's caches and session state, imported only when first used.

A module that the headless API, the CLI and a plain ``import`` reach decorates
its cached functions with :func:`cache_data` / :func:`cache_resource` from here
instead of ``st.cache_data`` / ``st.cache_resource``. The decorator wraps the
function at once but imports Streamlit and builds the real cache on the
function's first *call*, so importing the module costs nothing; once built,
the function is exactly ``st.cache_data(**options)(func)`` — the same hashing,
the same ``.clear()``, and the same entry in ``st.cache_data.clear()``.

:func:`session_state` is ``st.session_state`` once anything has imported
Streamlit, script run or not, and raises :class:`RuntimeError` while Streamlit
was never imported, as in a script that has only used the API and CLI
functions that need no cache yet. Callers already treat that as "no
runtime".
"""

from __future__ import annotations

import functools
import sys
import threading
from collections.abc import Callable, MutableMapping
from typing import Any, Generic, Literal, ParamSpec, TypeVar, cast, overload

P = ParamSpec("P")
R = TypeVar("R")

_Kind = Literal["cache_data", "cache_resource"]


class Deferred(Generic[P, R]):
    """A function whose Streamlit cache is built on its first call."""

    def __init__(
        self, func: Callable[P, R], kind: _Kind, options: dict[str, object]
    ) -> None:
        self._func = func
        self._kind: _Kind = kind
        self._options = options
        self._built: Callable[P, R] | None = None
        self._lock = threading.Lock()
        functools.update_wrapper(self, func)

    def _cached(self) -> Callable[P, R]:
        if self._built is None:
            with self._lock:
                if self._built is None:
                    import streamlit as st

                    decorator = getattr(st, self._kind)
                    self._built = decorator(**self._options)(self._func)
        assert self._built is not None
        return self._built

    def __getattr__(self, name: str) -> object:
        """The built cache's attributes (Streamlit's ``_info`` and the like)."""
        # Unset slots (copying, unpickling) and dunder probes (inspect,
        # hasattr) never build the cache, so introspection imports nothing.
        if name in {"_func", "_kind", "_options", "_built", "_lock"} or (
            name.startswith("__") and name.endswith("__")
        ):
            raise AttributeError(name)
        return getattr(self._cached(), name)

    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> R:
        return self._cached()(*args, **kwargs)

    def clear(self, *args: object, **kwargs: object) -> None:
        """Streamlit's ``.clear()`` (all entries, or the one for these
        arguments); nothing to clear before the first call."""
        if self._built is not None:
            self._built.clear(*args, **kwargs)  # ty: ignore[missing-attribute] -- Streamlit's cached function has clear()


@overload
def cache_data(func: Callable[P, R], /) -> Deferred[P, R]: ...
@overload
def cache_data(
    **options: object,
) -> Callable[[Callable[P, R]], Deferred[P, R]]: ...
def cache_data(
    func: Callable[P, R] | None = None, /, **options: object
) -> Deferred[P, R] | Callable[[Callable[P, R]], Deferred[P, R]]:
    """``st.cache_data``, with Streamlit imported on the first call."""
    if func is not None:
        return Deferred(func, "cache_data", options)
    return lambda f: Deferred(f, "cache_data", options)


@overload
def cache_resource(func: Callable[P, R], /) -> Deferred[P, R]: ...
@overload
def cache_resource(
    **options: object,
) -> Callable[[Callable[P, R]], Deferred[P, R]]: ...
def cache_resource(
    func: Callable[P, R] | None = None, /, **options: object
) -> Deferred[P, R] | Callable[[Callable[P, R]], Deferred[P, R]]:
    """``st.cache_resource``, with Streamlit imported on the first call."""
    if func is not None:
        return Deferred(func, "cache_resource", options)
    return lambda f: Deferred(f, "cache_resource", options)


def session_state() -> MutableMapping[str, Any]:
    """``st.session_state``; :class:`RuntimeError` before Streamlit is imported."""
    st = sys.modules.get("streamlit")
    if st is None:
        raise RuntimeError("Streamlit is not running")
    return cast("MutableMapping[str, Any]", st.session_state)
