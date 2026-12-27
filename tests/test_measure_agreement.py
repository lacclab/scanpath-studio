"""The reading measures agree with EyeLink's own report on the bundled demo.

The demo ships the EyeLink Data Viewer interest-area report beside its
fixations. `paper/paper_stats.py` drops every precomputed measure from the
words, places each fixation on a word from its coordinates alone, recomputes
the measures and scores them against the report: that is the manuscript's
validation, and here it is a gate. A change to fixation assignment, to a
measure's definition or to how a table is read that moves any word's value
fails this test, with the measure it moved named.
"""

from __future__ import annotations

import pytest

from paper import paper_stats

# Where the two definitions coincide, every word agrees.
EXACT = ("FFD", "FPRT", "RPD", "TFD", "fixation count", "skip")

# The words' columns the scores read, named here rather than taken from the
# script, so that one the script stops dropping is caught: the report's own
# value would then be scored against itself.
SCORED = (
    "first_fixation_duration_ms",
    "first_pass_gaze_duration_ms",
    "regression_path_duration_ms",
    "total_fixation_duration_ms",
    "n_fixations",
    "first_pass_skip_flag",
    "regression_in_flag",
    "regression_out_flag",
)

# The words of the demo's 36 paragraph readings, and those both pipelines saw
# fixated in first pass (the durations are compared over these).
WORDS = 3786
FIXATED = 1757

# The word where regression-in disagrees: the reader went from word 67 to a point
# on no word and from there to word 55. Scanpath Studio counts the return as a
# regression into word 55; EyeLink's report does not.
REGRESSION_IN_DIFFERS = [("l57_288", "l57_288_1_2_6_Adv", 55)]

# The words where regression-out disagrees. In each, Scanpath Studio flags a
# regression out of the furthest word the reader reached, and EyeLink's report
# flags none for that word while counting the same saccade as a regression into
# its target. The cause is not known: ten more exits of that kind agree.
REGRESSION_OUT_DIFFERS = [
    ("l37_273", "l37_273_2_1_2_Ele", 93),
    ("l37_273", "l37_273_2_1_5_Adv", 138),
    ("l57_288", "l57_288_1_2_1_Adv", 127),
    ("l57_288", "l57_288_1_2_2_Adv", 124),
    ("l57_288", "l57_288_1_2_3_Ele", 79),
    ("l57_288", "l57_288_1_2_6_Adv", 67),
    ("l7_183", "l7_183_2_1_4_Adv", 148),
    ("l7_183", "l7_183_2_1_5_Adv", 140),
    ("l7_183", "l7_183_2_2_2_Adv", 152),
    ("l7_183", "l7_183_2_2_3_Adv", 101),
    ("l7_183", "l7_183_2_2_5_Ele", 106),
]


@pytest.fixture(scope="module")
def reference():
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCANPATH_EXPERIMENTAL", "1")
        yield paper_stats.eyelink_reference()


def _scores(words, fixations, eyelink, raw) -> dict[str, object]:
    return paper_stats.validate(words, fixations, eyelink, raw, "geometry")


def test_recomputed_measures_match_the_eyelink_report(reference):
    scores = _scores(*reference)
    disagree = {name: scores[name] for name in EXACT if scores[name][0] != 1.0}
    assert not disagree, f"(share that agrees, n) per measure: {disagree}"
    assert {name: scores[name][1] for name in EXACT} == {
        "FFD": FIXATED,
        "FPRT": FIXATED,
        "RPD": FIXATED,
        "TFD": FIXATED,
        "fixation count": FIXATED,
        "skip": WORDS,
    }
    assert scores["regression in"][1] == scores["regression out"][1] == WORDS
    for flag, differs in (
        ("regression in", REGRESSION_IN_DIFFERS),
        ("regression out", REGRESSION_OUT_DIFFERS),
    ):
        found = scores[f"{flag} differs"]
        assert [(str(p), str(t), int(w)) for p, t, w in found] == differs, flag


def test_the_report_cannot_supply_the_answers(reference):
    """Every scored measure is dropped before recomputing, so the agreement
    is the tool's own: garbage in the report's columns of the words changes
    nothing."""
    words, fixations, eyelink, raw = reference
    assert set(SCORED) <= set(paper_stats.PRECOMPUTED)
    assert set(SCORED) <= set(words.columns), (
        "the demo no longer carries the report's measures to drop"
    )
    garbage = words.assign(**{c: -1 for c in paper_stats.PRECOMPUTED if c in words})
    assert _scores(garbage, fixations, eyelink, raw) == _scores(*reference)


def test_a_one_millisecond_change_is_caught(reference):
    words, fixations, eyelink, raw = reference
    longer = fixations.assign(duration_ms=fixations["duration_ms"] + 1)
    scores = _scores(words, longer, eyelink, raw)
    for name in ("FFD", "FPRT", "RPD", "TFD"):
        assert scores[name][0] == 0.0, name
    assert scores["skip"][0] == 1.0
