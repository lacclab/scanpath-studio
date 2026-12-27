"""`trial_picker`: the combos the trial pickers are built from."""

from __future__ import annotations

import pandas as pd


def test_combos_keep_the_text_mapped_flag_when_words_add_a_trial():
    """A trial only the Words table has joins the combos; the text-mapped
    flag rides along, so a trial-id fallback still names no text."""
    from scanpath_studio.dataio.data import TEXT_ID_MAPPED, text_column
    from scanpath_studio.ui.trial_picker import build_combo_options_for, combo_source

    fixations = pd.DataFrame(
        {
            "participant_id": ["p1"],
            "trial_id": ["t1"],
            "text_id": ["t1"],
            TEXT_ID_MAPPED: [False],
        }
    )
    words = pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t2"],
            "text_id": ["t1", "t2"],
            TEXT_ID_MAPPED: [False, False],
        }
    )
    combos, _, _ = build_combo_options_for(
        combo_source(fixations, words, None, composite_cols=())
    )
    assert set(combos["trial_id"]) == {"t1", "t2"}
    assert text_column(combos) is None
