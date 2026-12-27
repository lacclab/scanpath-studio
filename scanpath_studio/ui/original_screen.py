"""The sample data's answer screens on their original screen image.

The experiment drew "a)" to "d)" beside the answers, and the word boxes leave
those letters out. So moving to one of these screens turns the stimulus image on
and the drawn words, which would double it, off. Moving away puts both back.

Only a move does this, never a page that opens there: a link's settings are
drawn as the link states them. A reader who changes either setting on such a
screen has chosen, and the app leaves both alone from then on.

Both settings cover the whole figure, so the image stays off while the text is
redacted, which it would show, and in Compare, whose other panels may have no
image. A saved design and the export bundle take the settings as they are
without the switch (`without_original`).
"""

from __future__ import annotations

from collections.abc import Mapping

import streamlit as st

from ..shared.constants import DEMO_CHOICE
from ..shared.session_keys import (
    DATA_SOURCE_CHOICE,
    ORIGINAL_SCREEN_SHOWN,
    SINGLE_COMPARE_TOGGLE,
)

#: The sample data's screens that show the answers.
ANSWER_SCREENS = frozenset({"Answers", "QA"})

#: The two settings, as the app opens with them and on an answer screen.
_DRAWN: Mapping[str, bool] = {
    "global_show_stimulus_image": False,
    "global_show_word_labels": True,
}
_ORIGINAL: Mapping[str, bool] = {key: not value for key, value in _DRAWN.items()}

#: The session keys of the two settings.
SETTINGS = frozenset(_DRAWN)


def _current() -> dict[str, bool]:
    return {key: bool(st.session_state.get(key, _DRAWN[key])) for key in _DRAWN}


def _fits(screen: str | None) -> bool:
    """Whether ``screen`` belongs on its original image in the figure now."""
    ss = st.session_state
    return bool(
        ss.get(DATA_SOURCE_CHOICE) == DEMO_CHOICE
        and screen in ANSWER_SCREENS
        and not ss.get("global_redact_text")
        and not ss.get(SINGLE_COMPARE_TOGGLE)
    )


def settle(screen: str | None) -> None:
    """Fit the stimulus to ``screen``, which the main scanpath just moved to.

    Runs before the controls are drawn, so it can write their values."""
    ss = st.session_state
    shown = ss.get(ORIGINAL_SCREEN_SHOWN)
    current = _current()
    if shown and current != _ORIGINAL:
        ss[ORIGINAL_SCREEN_SHOWN] = shown = False
    if shown is False:
        return  # The reader chose for themselves.
    wanted = _fits(screen)
    if wanted and not shown and current == _DRAWN:
        ss.update(_ORIGINAL)
        ss[ORIGINAL_SCREEN_SHOWN] = True
    elif shown and not wanted:
        ss.update(_DRAWN)
        del ss[ORIGINAL_SCREEN_SHOWN]


def is_shown() -> bool:
    """Whether the app put the original screen up and it still stands."""
    return bool(st.session_state.get(ORIGINAL_SCREEN_SHOWN)) and _current() == _ORIGINAL


def hand_over() -> None:
    """End the app's switch before a settings file writes either setting: the
    file states the reader's own, over the settings without the switch."""
    if is_shown():
        st.session_state.update(_DRAWN)
    st.session_state.pop(ORIGINAL_SCREEN_SHOWN, None)


def without_original(settings: Mapping[str, object]) -> dict[str, object]:
    """``settings`` as the reader has them, without the app's own switch."""
    return {**settings, **_DRAWN} if is_shown() else dict(settings)


def keep_through_design() -> None:
    """Put the original screen back after a design preset reset both settings.

    A design that sets either one itself keeps its own."""
    if _current() == _DRAWN:
        st.session_state.update(_ORIGINAL)
