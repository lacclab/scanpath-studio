"""The trial-filter panel draws the same way for each pool it narrows.

Each case draws the **Narrow by** row, the filter popover's controls and the
chip picker over the bundled demo, the way the trial picker does for scanpath
A, for scanpath B (``cmp``), and with filters already set. A case checks one
fact; with ``SCANPATH_SNAPSHOT`` set it also writes the rendered tree, so two
checkouts can be compared when a change only restructures the panel (see
``tests/element_tree.py``).
"""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from tests.element_tree import snapshot, write_snapshot

CASES = ("scanpath_a", "scanpath_b", "narrowed", "range_set")


def _filters_app(case: str) -> None:
    import streamlit as st

    from scanpath_studio.dataio.data import (
        load_sample_data,
        normalize,
        propose_fixation_schema,
        propose_word_schema,
    )
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.ui import trial_filters_ui

    words_raw, fixations_raw = load_sample_data()
    words = normalize(TableKind.WORDS, words_raw, propose_word_schema(words_raw)).frame
    fixations = normalize(
        TableKind.FIXATIONS, fixations_raw, propose_fixation_schema(fixations_raw)
    ).frame
    prefix = "cmp" if case == "scanpath_b" else ""
    if case == "narrowed":
        reader = str(fixations["participant_id"].iloc[0])
        st.session_state["filter_participants"] = [reader]
    numeric = trial_filters_ui._numeric_filter_fields(words, fixations)
    st.session_state["_numeric"] = sorted(numeric)
    if case == "range_set" and numeric:
        col, (_frame, lo, hi) = next(iter(numeric.items()))
        st.session_state[trial_filters_ui._range_filter_key(col)] = (lo, (lo + hi) / 2)
    host = st.container()
    trial_filters_ui.render_narrow_by(
        words, fixations, prefix=prefix, text_host=host, part_host=host
    )
    st.session_state["_filters"] = trial_filters_ui.render_trial_filters(
        words, fixations, prefix=prefix, host=host
    )
    if not prefix:
        trial_filters_ui.render_trial_chip_picker(words, fixations, host=st.container())


@pytest.mark.timeout(180)
@pytest.mark.parametrize("case", CASES)
def test_each_filter_panel_draws(case):
    at = AppTest.from_function(_filters_app, args=(case,)).run(timeout=120)
    assert not at.exception, at.exception
    keys = {str(widget.key) for widget in at.multiselect}
    prefix = "cmp" if case == "scanpath_b" else ""
    assert any(key.startswith(f"_{prefix}filter_") for key in keys), keys
    if case == "narrowed":
        narrowing = at.session_state["_filters"].widget_keys
        assert "filter_participants" in narrowing, narrowing
    if case == "range_set" and at.session_state["_numeric"]:
        assert at.session_state["_filters"].filters, "a set range narrows the pool"
    write_snapshot(f"filters-{case}", snapshot(at))


@pytest.mark.parametrize(
    ("case", "prefix"), [("scanpath_a", ""), ("scanpath_b", "cmp")]
)
def test_unrestricted_categories_display_no_chips(case, prefix):
    at = AppTest.from_function(_filters_app, args=(case,))
    difficulty = f"{prefix}filter_difficulty_level"
    correct = f"{prefix}filter_is_correct"
    at.session_state[difficulty] = ["Ele", "Adv"]
    at.session_state[f"{prefix}_trial_filters_raw"] = {
        correct: ["Correct", "Incorrect"]
    }
    at.run(timeout=60)
    assert not at.exception, at.exception

    def picker(key):
        return next(w for w in at.multiselect if w.key.startswith(f"_{key}_"))

    for key in (difficulty, correct):
        assert picker(key).value == []
        assert picker(key).proto.placeholder == "All values"
        assert at.session_state[f"{prefix}_trial_filters_raw"][key] == []
    assert not at.session_state["_filters"].filters
    picker(difficulty).select("Adv").run()
    assert picker(difficulty).value == ["Adv"]
    assert difficulty in at.session_state["_filters"].widget_keys
    picker(difficulty).select("Ele").run()
    assert not at.exception, at.exception
    assert picker(difficulty).value == []
    assert not at.session_state["_filters"].filters
    picker(correct).select("Correct").run()
    assert correct in at.session_state["_filters"].widget_keys
    picker(correct).unselect("Correct").run()
    assert not at.session_state["_filters"].filters
