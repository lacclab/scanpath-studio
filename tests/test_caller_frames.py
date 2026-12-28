"""The reading lookups refuse a keyword they do not take, as an explicit
signature would, so a misspelt option never falls back to its default."""

from __future__ import annotations

import pytest

from scanpath_studio.dataio import caller_frames
from scanpath_studio.dataio.synthetic import (
    make_synthetic_fixations,
    make_synthetic_words,
)


@pytest.mark.parametrize(
    ("lookup", "extra"),
    [
        (caller_frames.resolve_trial, ()),
        (caller_frames.select_trial, ()),
        (caller_frames.select_part, (None,)),
    ],
)
def test_a_misspelt_keyword_is_refused(lookup, extra):
    words, fixations = make_synthetic_words(), make_synthetic_fixations()
    with pytest.raises(TypeError, match="'positions_need'"):
        lookup(words, fixations, None, None, *extra, positions_need=False)


def test_a_keyword_another_lookup_takes_is_refused():
    words, fixations = make_synthetic_words(), make_synthetic_fixations()
    with pytest.raises(TypeError, match="'default_first'"):
        caller_frames.select_part(
            words, fixations, None, None, None, default_first=True
        )
