"""Fixations placed by Word ID alone can say where in the word they landed.

A table with a Word ID and no X/Y puts each fixation at its word box's centre.
With a landing letter (1 = the word's first letter) the fixation is drawn over
that letter instead, on the word's glyph run (`measures.word_glyph_span`); with
a landing offset, that many pixels right of the box's left edge. A blank or
out-of-word value falls back to the centre, and the load says how many did.
Recorded X/Y always win.
"""

from __future__ import annotations

import warnings

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.analysis import aggregation, measures
from scanpath_studio.dataio import data

#: Two glyph-tight boxes: "word" (4 letters, 10 px each) and "hi" (2 letters).
WORDS = pd.DataFrame(
    {
        "participant_id": "p1",
        "trial_id": "t1",
        "word_id": [1, 2],
        "text": ["word", "hi"],
        "x": [100.0, 200.0],
        "y": 50.0,
        "width": [40.0, 20.0],
        "height": 20.0,
    }
)


def _fixations(**columns) -> pd.DataFrame:
    return pd.DataFrame({"participant_id": "p1", "trial_id": "t1", **columns})


def _load(fixations: pd.DataFrame) -> pd.DataFrame:
    _words, out = api.load_scanpath_data(WORDS, fixations, names="canonical")
    return out


def test_a_landing_letter_places_the_fixation_over_that_letter():
    out = _load(_fixations(word_id=[1, 1, 2], landing_letter=[1, 4, 2]))
    assert out["x"].tolist() == pytest.approx([105.0, 135.0, 215.0])
    assert out["y"].tolist() == pytest.approx([60.0, 60.0, 60.0])


def test_a_landing_offset_is_read_from_the_box_left_edge():
    out = _load(_fixations(word_id=[1, 2], landing_offset=[12.5, 3.0]))
    assert out["x"].tolist() == pytest.approx([112.5, 203.0])


def test_a_word_id_alone_still_lands_on_the_center():
    out = _load(_fixations(word_id=[1, 2]))
    assert out["x"].tolist() == pytest.approx([120.0, 210.0])
    assert not aggregation.landing_positions(WORDS, out).size


def test_first_fixation_keeps_each_recorded_axis_without_borrowing_from_the_next():
    out = _load(
        _fixations(word_id=[1, 1, 2], x=[None, 135.0, 205.0], y=[52.0, 56.0, None])
    )
    measured = measures.compute_per_word_measures(out, WORDS)
    assert pd.isna(measured.loc[0, "first_fix_x"])
    assert measured.loc[0, "first_fix_y"] == 52.0
    assert pd.isna(measured.loc[0, "initial_landing_position"])
    assert pd.isna(measured.loc[0, "initial_landing_distance"])
    assert measured.loc[1, "first_fix_x"] == 205.0
    assert pd.isna(measured.loc[1, "first_fix_y"])
    assert aggregation.landing_positions(WORDS, out) == pytest.approx([0.25])
    assert aggregation.landing_positions(measured) == pytest.approx([0.25])
    assert out["x"].tolist() == [120.0, 135.0, 205.0]


@pytest.mark.parametrize(
    "column, value", [("landing_letter", 3), ("landing_offset", 25)]
)
def test_supplied_landing_counts_but_fallback_centre_does_not(column, value):
    with pytest.warns(UserWarning, match="1 fixation with a within-word position"):
        out = _load(_fixations(word_id=[1, 2], **{column: [value, None]}))
    measured = measures.compute_per_word_measures(out, WORDS)
    assert measured.loc[0, "first_fix_x"] == 125.0
    assert pd.isna(measured.loc[1, "first_fix_x"])
    assert measured["first_fix_y"].isna().all()
    assert aggregation.landing_positions(WORDS, out) == pytest.approx([0.625])
    assert aggregation.landing_positions(measured) == pytest.approx([0.625])
    assert data.shareable_frame(out)["x"].isna().all()


def test_an_unusable_letter_falls_back_to_the_center_and_is_counted():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = _load(_fixations(word_id=[1, 1, 1, 2], landing_letter=[0, 5, None, 1]))
    assert out["x"].tolist() == pytest.approx([120.0, 120.0, 120.0, 205.0])
    said = " ".join(str(w.message) for w in caught)
    assert "3 fixations with a within-word position" in said


def test_recorded_coordinates_win():
    out = _load(_fixations(word_id=[1], x=[300.0], y=[10.0], landing_letter=[1]))
    assert out["x"].tolist() == [300.0]


def test_a_right_to_left_word_counts_its_letters_from_the_right():
    rtl = WORDS.assign(text=["שלום", "לא"])
    _w, out = api.load_scanpath_data(
        rtl, _fixations(word_id=[1, 2], landing_letter=[1, 1]), names="canonical"
    )
    assert out["x"].tolist() == pytest.approx([135.0, 215.0])


def test_the_landing_measure_reads_the_letter_back():
    """A fixation placed over letter n reads landing position n + 0.5: the
    centre of that letter on the measure's 1-based letter scale."""
    words, fixations = api.load_scanpath_data(
        WORDS, _fixations(word_id=[1, 2], landing_letter=[3, 2]), names="canonical"
    )
    base = words[[c for c in WORDS.columns if c in words.columns]]
    out = measures.compute_per_word_measures(fixations, base)
    assert out["initial_landing_position"].tolist() == pytest.approx([3.5, 2.5])


def test_render_places_by_a_landing_letter(tmp_path):
    from scanpath_studio import cli

    words, fixations = tmp_path / "words.csv", tmp_path / "fix.csv"
    WORDS.to_csv(words, index=False)
    _fixations(word_id=[1, 2], landing_letter=[1, 2], duration=[200, 220]).to_csv(
        fixations, index=False
    )
    out = tmp_path / "figure.html"
    cli.main(
        ["render", "--words", str(words), "--fixations", str(fixations), "-o", str(out)]
    )
    assert out.stat().st_size > 0


def test_placement_follows_the_mapping_not_a_column_name():
    """A column named like the field but left unmapped places nothing."""
    fixations = _fixations(word_id=[1, 2], landing_letter=[1, 2])
    _w, out = api.load_scanpath_data(
        WORDS,
        fixations,
        fixation_schema={
            "participant": "participant_id",
            "trial": "trial_id",
            "word_id": "word_id",
            "landing_letter": None,
        },
        keep_columns=["landing_letter"],
        names="canonical",
    )
    assert out["x"].tolist() == pytest.approx([120.0, 210.0])


def test_an_offset_on_the_right_edge_belongs_to_the_next_word():
    out = _load(_fixations(word_id=[1], landing_offset=[40.0]))
    assert out["x"].tolist() == pytest.approx([120.0])
