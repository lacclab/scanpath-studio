"""Runtime checks for keywords a function takes as one ``TypedDict``.

A function with more options than the argument cap takes them as
``**options: Unpack[SomeOptions]``. The type checker holds callers to the
dictionary's keys, but Python does not, so a misspelt keyword would silently
fall back to its default. :func:`check_keywords` raises a ``TypeError``
instead, as an explicit signature would.

Under postponed annotations a ``Required[...]`` key is still a string at
runtime, so the class may list it as optional: the required keys are named by
the caller.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping


def check_keywords(
    given: Mapping[str, object],
    options: type,
    required: Iterable[str],
    function: str,
) -> None:
    """Raise ``TypeError`` for a keyword that is not a key of the ``TypedDict``
    ``options``, or for a missing one of ``required``."""
    accepted = getattr(options, "__required_keys__", frozenset()) | getattr(
        options, "__optional_keys__", frozenset()
    )
    if unknown := sorted(set(given) - accepted):
        raise TypeError(
            f"{function}() got an unexpected keyword argument {unknown[0]!r}"
        )
    if missing := [key for key in required if key not in given]:
        raise TypeError(
            f"{function}() missing required keyword argument {missing[0]!r}"
        )
