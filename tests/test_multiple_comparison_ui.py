"""Tests for the Multiple Comparison tab's table-formatting / help-text helpers.

These are pure (Styler / string) helpers, so they're unit-testable without
spinning up the full Streamlit app — guarding the best-model highlight direction
and the placeholder formatting against regressions.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.analysis.similarity import METRICS
from scanpath_studio.ui.comparisons_tab import (
    _best_model_indices,
    _c_convergence,
    _collect_generations,
    _comparison_panel_settings,
    _comparison_trial_words,
    _generation_column_options,
    _scores,
    _style_similarity_table,
)
from scanpath_studio.ui.tabs import _slice_fix_range

_PLACEHOLDER_LABELS = [m.label for m in METRICS if m.fn is None]


def _sample_table() -> pd.DataFrame:
    columns = ["Model"] + [m.label for m in METRICS]
    row1 = {"Model": "Model 1", "NLD": 0.30}
    row2 = {"Model": "Model 2", "NLD": 0.70}
    for label in _PLACEHOLDER_LABELS:
        row1[label] = np.nan
        row2[label] = np.nan
    return pd.DataFrame([row1, row2], columns=columns)


def test_best_model_indices_picks_min_for_nld():
    table = _sample_table()
    best = _best_model_indices(table)
    # NLD is lower-is-better -> Model 1 (row 0) is best.
    assert best["NLD"] == 0
    # Placeholder columns get no entry.
    for label in _PLACEHOLDER_LABELS:
        assert label not in best


def test_best_model_indices_ignores_all_nan_columns():
    table = _sample_table()
    table["NLD"] = np.nan
    assert _best_model_indices(table) == {}


def test_style_table_formats_placeholders_and_highlights_best():
    table = _sample_table()
    html = _style_similarity_table(table).to_html()
    # Placeholder NaN cells render as the em-dash.
    assert "—" in html
    # The best (min-NLD) cell is tinted green.
    assert "#d4edda" in html
    # Real values are formatted to 3 decimals.
    assert "0.300" in html and "0.700" in html


def test_style_table_headers_carry_direction_arrows():
    table = _sample_table()
    html = _style_similarity_table(table).to_html()
    # NLD is lower-is-better -> down arrow in its header.
    assert "NLD ↓" in html
    # The higher-is-better placeholders (ScanMatch, MultiMatch) get an up arrow.
    assert "↑" in html


def _fix_frame(n: int) -> pd.DataFrame:
    return pd.DataFrame({"order_in_trial": range(1, n + 1), "x": range(n)})


def test_slice_fix_range_windows_by_order_index():
    # Keep only fixations whose 1-based order index is in [start, end].
    sliced = _slice_fix_range(_fix_frame(10), (3, 6))
    assert list(sliced["order_in_trial"]) == [3, 4, 5, 6]


def test_slice_fix_range_none_is_identity():
    frame = _fix_frame(5)
    # A None window (full trial) returns the frame untouched.
    assert _slice_fix_range(frame, None) is frame
    # A frame without the order column is also returned unchanged.
    no_order = pd.DataFrame({"x": [1, 2, 3]})
    assert _slice_fix_range(no_order, (1, 2)) is no_order


# --- Generation-column selection + collection --------------------------------


def _gen_fixations(text_col: str = "text_id") -> pd.DataFrame:
    """One text (A) read by three readers + a second text (B); a `model` column
    tags each row's generation. ``text_col`` names the text identifier — real
    normalized fixations use ``text_id``, not always ``paragraph_id``."""
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p2", "p2", "p3", "pX"],
            "trial_id": ["t1", "t1", "t2", "t2", "t3", "tX"],
            text_col: ["A", "A", "A", "A", "A", "B"],
            "model": ["human", "human", "gpt", "gpt", "claude", "human"],
            "x": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
            "y": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
            "duration_ms": [100, 120, 90, 80, 110, 70],
            "order_in_trial": [1, 2, 1, 2, 1, 1],
        }
    )


def test_generation_column_options_excludes_coordinates_and_ranks_hints():
    opts = _generation_column_options(_gen_fixations())
    # Continuous / coordinate columns are never offered as a generation id.
    for excluded in ("x", "y", "duration_ms", "order_in_trial"):
        assert excluded not in opts
    # A generation-y name ranks first; participant/trial ids come next.
    assert opts[0] == "model"
    assert set(opts) >= {"model", "participant_id", "trial_id"}


def test_generation_column_options_empty_frame():
    assert _generation_column_options(pd.DataFrame()) == []


def test_collect_generations_matches_selected_field_value_across_texts():
    fix = _gen_fixations()
    gens = _collect_generations(
        fix, fix[fix["trial_id"] == "t1"], "model", ("p1", "t1")
    )
    # The comparison field is a selector. The other human trial survives even
    # though it is text B; the selected p1/t1 trial is excluded.
    assert set(gens) == {("pX", "tX")}
    assert len(gens) == 1
    assert set(gens[("pX", "tX")]["text_id"]) == {"B"}


def test_collect_generations_by_participant_id():
    fix = _gen_fixations()
    fix = pd.concat(
        [
            fix,
            pd.DataFrame(
                {
                    "participant_id": ["p1"],
                    "trial_id": ["t4"],
                    "text_id": ["B"],
                    "model": ["human"],
                    "x": [7.0],
                    "y": [1.0],
                    "duration_ms": [80],
                    "order_in_trial": [1],
                }
            ),
        ],
        ignore_index=True,
    )
    gens = _collect_generations(
        fix, fix[fix["trial_id"] == "t1"], "participant_id", ("p1", "t1")
    )
    # Participant matching crosses texts and returns one panel per trial.
    assert set(gens) == {("p1", "t4")}


def test_collect_generations_none_when_only_selected_matches():
    fix = _gen_fixations()
    # Claude occurs only on p3/t3, so no other trial matches that value.
    gens = _collect_generations(
        fix, fix[fix["trial_id"] == "t3"], "model", ("p3", "t3")
    )
    assert gens == {}


def test_collect_generations_can_match_on_paragraph_id():
    fix = _gen_fixations(text_col="paragraph_id")
    assert "text_id" not in fix.columns
    gens = _collect_generations(
        fix, fix[fix["trial_id"] == "t1"], "paragraph_id", ("p1", "t1")
    )
    # Matching on the text field yields the other readings of A, one per trial.
    assert set(gens) == {("p2", "t2"), ("p3", "t3")}


def test_generation_column_options_excludes_within_trial_ids():
    fix = _gen_fixations()
    fix["word_id"] = [10, 11, 10, 11, 10, 12]
    fix["fixation_id"] = [1, 2, 3, 4, 5, 6]
    opts = _generation_column_options(fix)
    # Per-fixation identifiers aren't generation columns.
    assert "word_id" not in opts and "fixation_id" not in opts
    assert "model" in opts


def test_generation_column_options_skips_unhashable_columns():
    # A list/JSON-valued column (e.g. comprehension_questions) must be
    # skipped, not crash nunique() with TypeError.
    fix = _gen_fixations()
    fix["questions"] = [["a"], ["b"], ["a"], ["b"], ["a"], ["c"]]
    opts = _generation_column_options(fix)  # must not raise
    assert "questions" not in opts
    assert "model" in opts


def test_collect_generations_preserves_distinct_matching_trials():
    fix = pd.DataFrame(
        {
            "participant_id": ["p1", "p2", "p3", "p4"],
            "trial_id": ["t1", "t2", "t3", "t4"],
            "text_id": ["A", "A", "A", "A"],
            "gen": [0, 0, "0", 0],
            "x": [1.0, 2.0, 3.0, 4.0],
            "y": [1.0, 1.0, 1.0, 1.0],
            "duration_ms": [1, 1, 1, 1],
            "order_in_trial": [1, 1, 1, 1],
        }
    )
    gens = _collect_generations(fix, fix[fix["trial_id"] == "t1"], "gen", ("p1", "t1"))
    # Each matching trial gets its own panel; the string "0" is not int 0.
    assert set(gens) == {("p2", "t2"), ("p4", "t4")}


def test_comparison_panels_use_the_candidate_words_and_keep_text_visible():
    words = pd.DataFrame(
        {
            "participant_id": ["p1", "pX"],
            "trial_id": ["t1", "tX"],
            "text_id": ["A", "B"],
            "text": ["alpha", "beta"],
        }
    )
    candidate = _gen_fixations().query("trial_id == 'tX'")

    selected_words = _comparison_trial_words(words, candidate)
    assert selected_words["text"].tolist() == ["beta"]

    settings = _comparison_panel_settings(
        {
            "show_text": True,
            "color_by": None,
            "fixation_color": "#123456",
        }
    )
    assert settings["show_text"] is True
    assert settings["color_by"] is None
    assert settings["fixation_color"] == "#123456"


def test_the_grid_keeps_by_line_colouring_off_when_the_rail_says_line(
    normalized_words_df, normalized_fixations_df
):
    """The grid switches by-line colouring off (`color_by_line: False`), but
    the builders also read the rail's own `color_by="line"` as colour-by-line —
    so with the rail on "line", every panel would grow per-line legend entries
    unless the grid neutralises the value as well."""
    from scanpath_studio.figures.plots import FigureSettings, make_scanpath_figure

    settings = _comparison_panel_settings({"color_by": "line", "color_by_line": True})
    fig = make_scanpath_figure(
        normalized_words_df,
        normalized_fixations_df,
        settings=FigureSettings.from_mapping(
            settings, canvas_width=1920, canvas_height=1080, base_font_size=16
        ),
    )
    assert not [t.name for t in fig.data if str(t.name).startswith("line: ")]


def test_match_offers_same_text_first_then_conditions_once():
    """The two readings-of-interest lead, ids are not conditions, and
    no field is offered twice."""
    from scanpath_studio.dataio.column_names import ColumnNames
    from scanpath_studio.ui.comparisons_tab import (
        _MATCH_SAME_PARTICIPANT,
        _MATCH_SAME_TEXT,
        _match_options,
    )

    fix = _gen_fixations()
    fix["TRIAL_INDEX"] = [1, 1, 2, 2, 3, 4]
    opts = _match_options(fix, ColumnNames({}))
    assert opts[:2] == [_MATCH_SAME_TEXT, _MATCH_SAME_PARTICIPANT]
    assert "model" in opts
    for not_a_condition in ("participant_id", "trial_id", "text_id", "TRIAL_INDEX"):
        assert not_a_condition not in opts
    assert len(opts) == len(set(opts))


def test_same_text_shows_other_participants_only():
    from scanpath_studio.ui.comparisons_tab import _MATCH_SAME_TEXT, _resolve_match

    fix = _gen_fixations()
    # p1 rereads text A: a second trial of the same participant.
    reread = fix[fix["trial_id"] == "t1"].assign(trial_id="t1b")
    fix = pd.concat([fix, reread], ignore_index=True)
    column, differ = _resolve_match(_MATCH_SAME_TEXT, fix)
    gens = _collect_generations(
        fix, fix[fix["trial_id"] == "t1"], column, ("p1", "t1"), differ_col=differ
    )
    assert set(gens) == {("p2", "t2"), ("p3", "t3")}


# --- Two readings whose ids join to the same label ---------------------------

#: `(p1, "t1 · t2")` and `("p1 · t1", "t2")` both read `p1 · t1 · t2` once
#: joined, so the collector must not key on that label; `p9` sorts after both.
_LOOKALIKE_READINGS = [
    ("p0", "base"),
    ("p1", "t1 · t2"),
    ("p1 · t1", "t2"),
    ("p9", "z"),
]


def _lookalike_frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    words = pd.DataFrame(
        [
            {
                "participant_id": p,
                "trial_id": t,
                "text_id": "same",
                "word_id": i,
                "text": w,
                "x": 10.0 + 60 * i,
                "y": 20.0,
                "width": 50.0,
                "height": 20.0,
            }
            for p, t in _LOOKALIKE_READINGS
            for i, w in enumerate(["one", "two"])
        ]
    )
    fixations = pd.DataFrame(
        [
            {
                "participant_id": p,
                "trial_id": t,
                "text_id": "same",
                "x": 20.0 + 60 * i,
                "y": 30.0,
                "duration_ms": 200,
                "timestamp_ms": 250 * i,
                "fixation_id": i,
                "order_in_trial": i + 1,
            }
            for p, t in _LOOKALIKE_READINGS
            for i in range(2)
        ]
    )
    return words, fixations


def test_readings_whose_labels_match_are_two_matches():
    _words, fix = _lookalike_frames()
    selected = fix[fix["participant_id"] == "p0"]
    gens = _collect_generations(fix, selected, "text_id", ("p0", "base"))
    assert list(gens) == [("p1", "t1 · t2"), ("p1 · t1", "t2"), ("p9", "z")]
    assert gens[("p1", "t1 · t2")]["participant_id"].unique().tolist() == ["p1"]
    assert gens[("p1 · t1", "t2")]["participant_id"].unique().tolist() == ["p1 · t1"]


def test_lookalike_readings_are_labelled_apart():
    from scanpath_studio.ui.comparisons_tab import (
        _MATCH_SAME_PARTICIPANT,
        _reading_labels,
    )

    readings = [("p1", "t1 · t2"), ("p1 · t1", "t2"), ("p9", "z")]
    labels = _reading_labels(readings)
    assert labels[("p9", "z")] == "p9 · z"
    assert labels[("p1", "t1 · t2")] != labels[("p1 · t1", "t2")]
    assert labels[("p1", "t1 · t2")] == "participant p1, trial t1 · t2"
    # Two of one participant's readings of a text share the caption *Text A*.
    panels = {
        (p, t): pd.DataFrame({"participant_id": [p], "trial_id": [t], "text_id": ["A"]})
        for p, t in (("p1", "a"), ("p1", "a_r2"))
    }
    captions = _captions(_MATCH_SAME_PARTICIPANT, panels, ("p1", "b"), text_id="B")
    assert captions == {
        ("p1", "b"): "Text B (selected)",
        ("p1", "a"): "Text A (p1 · a)",
        ("p1", "a_r2"): "Text A (p1 · a_r2)",
    }


def _lookalike_comparisons_app() -> None:
    from scanpath_studio.ui import comparisons_tab
    from tests.test_mode_parity import _viz
    from tests.test_multiple_comparison_ui import _lookalike_frames

    words, fixations = _lookalike_frames()
    comparisons_tab.render_multiple_comparison_tab(
        comparisons_tab.SelectedReading(
            "p0",
            "base",
            words[words["participant_id"] == "p0"],
            fixations[fixations["participant_id"] == "p0"],
        ),
        comparisons_tab.ComparisonPool(words, fixations),
        screen=comparisons_tab.PanelScreen(400, 200, 14, "Arial"),
        viz_settings=_viz(),
    )


def test_lookalike_readings_get_a_panel_each_on_a_page_of_two(monkeypatch):
    """Both readings are drawn, each in its own panel, when
    a page holds two — and the similarity table names all three apart."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import comparisons_tab

    monkeypatch.setattr(comparisons_tab, "_GEN_PAGE_SIZE", 2)
    at = AppTest.from_function(_lookalike_comparisons_app).run(timeout=60)
    assert not at.exception, at.exception
    panels = [c.value for c in at.caption if str(c.value).startswith("**")]
    assert len(panels) == 2, panels
    assert panels[0].startswith("**p1**")
    assert panels[1].startswith("**p1 · t1**")
    # The suite runs with similarity on (conftest), so every match is scored.
    trials = at.dataframe[0].value["Trial"].tolist()
    assert len(set(trials)) == len(trials) == 3, trials


# --- The grid pages through every match --------------------------------------


def _panel_captions_shown(at) -> list[str]:
    return [c.value for c in at.caption if str(c.value).startswith("**")]


def _count_line(at) -> str:
    return next(c.value for c in at.caption if "match" in str(c.value))


def test_the_grid_shows_one_page_and_says_how_to_see_more(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import comparisons_tab

    monkeypatch.setattr(comparisons_tab, "_GEN_PAGE_SIZE", 2)
    at = AppTest.from_function(_lookalike_comparisons_app).run(timeout=60)
    assert not at.exception, at.exception
    assert len(_panel_captions_shown(at)) == 2
    assert _count_line(at) == "Showing 1–2 of 3 matches. Pick a page to see more."
    # A pager above the grid and one under it.
    assert len(at.pagination) == 2

    at.session_state["multi_gen_page"] = 2
    at.run(timeout=60)
    assert not at.exception, at.exception
    assert [c.split(" · NLD")[0] for c in _panel_captions_shown(at)] == ["**p9**"]
    assert _count_line(at) == "Showing 3 of 3 matches. Pick a page to see more."


def test_one_page_has_no_pager():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_lookalike_comparisons_app).run(timeout=60)
    assert not at.exception, at.exception
    assert _count_line(at) == "3 matches."
    assert not at.pagination


def test_another_match_set_starts_on_page_one(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import comparisons_tab

    monkeypatch.setattr(comparisons_tab, "_GEN_PAGE_SIZE", 2)
    at = AppTest.from_function(_lookalike_comparisons_app)
    at.session_state["multi_gen_page"] = 2
    at.session_state[comparisons_tab._GEN_PAGE_FOR_KEY] = ("another trial",)
    at.run(timeout=60)
    assert not at.exception, at.exception
    assert _count_line(at).startswith("Showing 1–2 of 3")


def test_either_pager_moves_both(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import comparisons_tab

    monkeypatch.setattr(comparisons_tab, "_GEN_PAGE_SIZE", 2)
    at = AppTest.from_function(_lookalike_comparisons_app).run(timeout=60)
    at.pagination[1].set_value(2).run(timeout=60)
    assert [pager.value for pager in at.pagination] == [2, 2]
    at.pagination[0].set_value(1).run(timeout=60)
    assert [pager.value for pager in at.pagination] == [1, 1]
    assert not at.exception


# --- The chips above the plot, for the selected trial and its matches --------


def test_matches_are_in_number_order():
    from scanpath_studio.ui.comparisons_tab import _reading_order

    readings = [("10", "t"), ("2", "t"), ("1", "t2"), ("1", "t10"), ("007", "t")]
    assert sorted(readings, key=_reading_order) == [
        ("1", "t2"),
        ("1", "t10"),
        ("2", "t"),
        ("007", "t"),
        ("10", "t"),
    ]
    # Mixed types, a missing id and a non-ASCII digit still sort.
    sorted([(1, None), ("²x", "a"), (float("nan"), "b")], key=_reading_order)


def _chip_tables(at) -> list[str]:
    return [m.value for m in at.markdown if "sps-chip-table" in str(m.value)]


def test_the_matches_get_the_chip_table_one_row_each(monkeypatch):
    import re

    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import comparisons_tab

    monkeypatch.setattr(comparisons_tab, "_GEN_PAGE_SIZE", 2)
    at = AppTest.from_function(_lookalike_comparisons_app)
    at.session_state["trial_chip_fields"] = ["participant_id", "@fixation_count"]
    at.run(timeout=60)
    assert not at.exception, at.exception
    (table,) = _chip_tables(at)
    rows = re.findall(r'<th scope="row" class="sps-ct-side">([^<]*)</th>', table)
    # The selected trial, then the page's matches, named as their panels are.
    assert rows == ["p0 (selected)", "p1", "p1 · t1"]
    # The chosen fields, as the table above the plot heads them.
    assert "Number of fixations" in table
    # Every reading has two fixations: one value they share, written quieter.
    assert table.count('class="sps-ct-num sps-ct-same">2<') == 3


def test_no_chip_fields_no_table():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_lookalike_comparisons_app)
    at.session_state["trial_chip_fields"] = []
    at.run(timeout=60)
    assert not at.exception, at.exception
    assert not _chip_tables(at)


def test_drawing_the_kept_matches_leaves_them_as_they_were():
    """The matches are kept between reruns and handed out as they are, so
    nothing that draws, labels or scores them may write into them."""
    from scanpath_studio.dataio import data
    from tests.test_rerun_work import VIEWS, _drawn

    at = _drawn(*VIEWS["scanpath · Comparisons"])
    _key, matches = at.session_state[data._FRAME_CACHE_KEY]["comparison_matches"]
    assert matches, "the demo's first reading has matches"
    before = {reading: frame.copy() for reading, frame in matches.items()}
    at.session_state["global_saccade_width"] = 3.5
    at.run()
    at.run()
    assert not at.exception, at.exception
    # The same matches were handed out again: a miss would build new ones and
    # leave these untouched however they were drawn.
    assert at.session_state[data._FRAME_CACHE_KEY]["comparison_matches"][1] is matches
    for reading, frame in before.items():
        pd.testing.assert_frame_equal(matches[reading], frame)


# --- The grid on chart axes ---------------------------------------------------


def _chart_comparisons_app() -> None:
    """The look-alike grid with the rail's Axes on fixation order x word id,
    the matches' scanpaths of different lengths."""
    import pandas as pd

    from scanpath_studio.ui import comparisons_tab
    from tests.test_mode_parity import _viz
    from tests.test_multiple_comparison_ui import _lookalike_frames

    words, fixations = _lookalike_frames()
    fixations["word_id"] = fixations["fixation_id"]
    longer = fixations[fixations["participant_id"] == "p9"].assign(
        order_in_trial=lambda f: f["order_in_trial"] + 5, word_id=0
    )
    fixations = pd.concat([fixations, longer], ignore_index=True)
    comparisons_tab.render_multiple_comparison_tab(
        comparisons_tab.SelectedReading(
            "p0",
            "base",
            words[words["participant_id"] == "p0"],
            fixations[fixations["participant_id"] == "p0"],
        ),
        comparisons_tab.ComparisonPool(words, fixations),
        screen=comparisons_tab.PanelScreen(400, 200, 14, "Arial"),
        viz_settings={**_viz(), "x_field": "order_in_trial", "y_field": "word_id"},
    )


def test_the_grid_follows_the_rail_axes_with_one_x_range_per_page(monkeypatch):
    """With the rail on chart axes every panel is that chart, and the page's
    panels share one X range, so the longer scanpath reads as longer."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import comparisons_tab, tabs

    built = []
    real_make = tabs.make_scanpath_figure

    def recording_make(words, fix, **kwargs):
        built.append((kwargs["x_field"], kwargs["y_field"]))
        return real_make(words, fix, **kwargs)

    shown = []
    real_render = comparisons_tab.render_true_scale_chart

    def recording_render(fig, **kwargs):
        shown.append(fig.layout.xaxis.range)
        return real_render(fig, **kwargs)

    monkeypatch.setattr(tabs, "make_scanpath_figure", recording_make)
    monkeypatch.setattr(comparisons_tab, "render_true_scale_chart", recording_render)
    at = AppTest.from_function(_chart_comparisons_app).run(timeout=60)
    assert not at.exception, at.exception
    assert built and set(built) == {("order_in_trial", "word_id")}
    assert len(shown) == 3
    assert len({tuple(r) for r in shown}) == 1, shown
    low, high = shown[0]
    assert low < 1 and high > 7  # orders 1..2 and the longer reading's 6..7


def test_shared_chart_range_pads_and_ignores_frames_without_the_field():
    from scanpath_studio.ui.comparisons_tab import _shared_chart_range

    frames = [
        pd.DataFrame({"order_in_trial": [1, 2]}),
        pd.DataFrame({"order_in_trial": [1, 40, np.nan]}),
        pd.DataFrame({"x": [3.0]}),
    ]
    low, high = _shared_chart_range(frames, "order_in_trial")
    assert low < 1 and high > 40
    assert _shared_chart_range([pd.DataFrame({"x": [1.0]})], "order_in_trial") is None


def test_condition_matches_on_one_trial_are_captioned_by_participant():
    """Matching on a field every panel shares, when several readers' readings
    are filed under one trial id, puts every panel on the same trial; each is
    then named by its reader, not by that trial."""
    panels = {
        (p, "T"): pd.DataFrame(
            {"participant_id": [p], "trial_id": ["T"], "text_id": ["A"]}
        )
        for p in ("r1 · session A", "r1 · session B")
    }
    captions = _captions("source_trial_id", panels, ("r1 · session C", "T"))
    assert captions == {
        ("r1 · session C", "T"): "r1 · session C (selected)",
        ("r1 · session A", "T"): "r1 · session A",
        ("r1 · session B", "T"): "r1 · session B",
    }
    # Different trials keep the trial caption.
    mixed = {
        ("r1", t): pd.DataFrame({"participant_id": ["r1"], "trial_id": [t]})
        for t in ("T1", "T2")
    }
    assert _captions("model", mixed, ("r0", "T0")) == {
        ("r0", "T0"): "T0 (selected)",
        ("r1", "T1"): "T1",
        ("r1", "T2"): "T2",
    }
    # So does one match, unless it is filed under the selected trial's id.
    one = {("r1", "T1"): mixed["r1", "T1"]}
    assert _captions("model", one, ("r0", "T0"))["r1", "T1"] == "T1"
    assert _captions("model", one, ("r0", "T1")) == {
        ("r0", "T1"): "r0 (selected)",
        ("r1", "T1"): "r1",
    }


def _captions(choice, panels, selected, text_id="A") -> dict:
    """The page's names for ``panels`` beside the ``selected`` reading."""
    from scanpath_studio.ui.comparisons_tab import (
        SelectedReading,
        _panel_captions,
        _reading_labels,
    )

    participant, trial = selected
    fixations = pd.DataFrame(
        {"participant_id": [participant], "trial_id": [trial], "text_id": [text_id]}
    )
    return _panel_captions(
        choice,
        panels,
        "text_id",
        _reading_labels([selected, *panels]),
        SelectedReading(participant, trial, pd.DataFrame(), fixations),
    )


def test_a_match_by_the_selected_participant_is_named_apart_from_it():
    """A participant's two readings of one text are each named with their
    trial, the selected one's still marked; the other readers keep plain names."""
    from scanpath_studio.ui.comparisons_tab import _MATCH_SAME_TEXT

    panels = {
        (p, t): pd.DataFrame({"participant_id": [p], "trial_id": [t], "text_id": ["A"]})
        for p, t in (("Human", "second"), ("SWIFT", "run"))
    }
    assert _captions(_MATCH_SAME_TEXT, panels, ("Human", "first")) == {
        ("Human", "first"): "Human · first (selected)",
        ("Human", "second"): "Human · second",
        ("SWIFT", "run"): "SWIFT",
    }


def _numbered_participants_app(axes=("x", "y"), letters=False) -> None:
    """Readers whose ids are bare numbers, the selected one's *0*."""
    from scanpath_studio.ui import comparisons_tab
    from tests.test_mode_parity import _viz
    from tests.test_multiple_comparison_ui import _lookalike_frames

    words, fixations = _lookalike_frames()
    ids = {"p0": "0", "p1": "1", "p1 · t1": "2", "p9": "9"}
    if letters:
        ids = {pid: f"r{number}" for pid, number in ids.items()}
    for frame in (words, fixations):
        frame["participant_id"] = frame["participant_id"].map(ids)
    own = ids["p0"]
    comparisons_tab.render_multiple_comparison_tab(
        comparisons_tab.SelectedReading(
            own,
            "base",
            words[words["participant_id"] == own],
            fixations[fixations["participant_id"] == own],
        ),
        comparisons_tab.ComparisonPool(words, fixations),
        screen=comparisons_tab.PanelScreen(400, 200, 14, "Arial"),
        viz_settings={**_viz(), "x_field": axes[0], "y_field": axes[1]},
    )


@pytest.mark.parametrize("letters", [False, True])
def test_number_ids_are_headed_participant_once(monkeypatch, letters):
    shown = _figures_shown(monkeypatch)
    at = _overlay_app(
        _numbered_participants_app,
        kwargs={"letters": letters},
        trial_chip_fields=["@fixation_count"],
    )
    assert not at.exception, at.exception
    ((_key, fig),) = shown
    (table,) = _chip_tables(at)
    assert fig.layout.legend.title.text == (None if letters else "Participant")
    assert table.count("Participant") == (0 if letters else 1)
    # The Participant chip's column already heads them.
    at.session_state["trial_chip_fields"] = ["participant_id"]
    at.run(timeout=60)
    assert _chip_tables(at)[0].count('<th scope="col"') == 1
    names = [t.name for t in fig.data if t.showlegend]
    assert not any("Participant" in name for name in names)


def test_one_number_id_on_the_page_is_enough_for_the_heading():
    from scanpath_studio.ui.comparisons_tab import _participant_title

    assert _participant_title(["Human", "101"]) == "Participant"
    assert _participant_title(["Human", "p1"]) is None


@pytest.mark.parametrize("chips", [[], ["@fixation_count"]])
def test_a_grid_of_number_ids_says_what_they_are_once(chips):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_numbered_participants_app)
    at.session_state["trial_chip_fields"] = chips
    at.run(timeout=60)
    assert not at.exception, at.exception
    said = [c.value for c in at.caption].count("Named by participant.")
    headed = sum(table.count("Participant") for table in _chip_tables(at))
    assert (said, headed) == ((0, 1) if chips else (1, 0))


def test_a_moved_legend_takes_its_title_with_it():
    from scanpath_studio.figures.plots import make_readings_overlay_figure

    words, fixations = _lookalike_frames()
    fig = make_readings_overlay_figure(
        words[words["participant_id"] == "p0"],
        [("0 (selected)", fixations[fixations["participant_id"] == "p0"])],
        legend_title="Participant",
        canvas_width=400,
        canvas_height=200,
        base_font_size=14,
        legend_layout={"compare": {"position": "right-outside"}},
    )
    (named,) = [t for t in fig.data if t.showlegend]
    assert named.legend not in (None, "legend")
    assert fig.layout[named.legend].title.text == "Participant"
    assert not fig.layout.legend.title.text


def _wordless_comparisons_app(axes=("order_in_trial", "word_id"), clock=False) -> None:
    """The look-alike grid with no word boxes at all, as a dataset loaded from
    its fixations alone has."""
    from scanpath_studio.ui import comparisons_tab
    from tests.test_mode_parity import _viz
    from tests.test_multiple_comparison_ui import _lookalike_frames

    words, fixations = _lookalike_frames()
    fixations["word_id"] = fixations["fixation_id"]
    fixations[["x", "y"]] = float("nan")
    if clock:
        # Two readers recorded far apart on the session clock.
        fixations["timestamp_ms"] = (
            fixations["order_in_trial"] * 250.0
            + (fixations["participant_id"] != "p0") * 3_000_000.0
        )
    comparisons_tab.render_multiple_comparison_tab(
        comparisons_tab.SelectedReading(
            "p0",
            "base",
            words.iloc[:0],
            fixations[fixations["participant_id"] == "p0"],
        ),
        comparisons_tab.ComparisonPool(words.iloc[:0], fixations),
        screen=comparisons_tab.PanelScreen(400, 200, 14, "Arial"),
        viz_settings={**_viz(), "x_field": axes[0], "y_field": axes[1]},
    )


@pytest.mark.parametrize("on_chart", [True, False])
def test_a_reading_chart_grid_needs_no_word_boxes(monkeypatch, on_chart):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import comparisons_tab

    shown = []
    real_render = comparisons_tab.render_true_scale_chart

    def recording_render(fig, **kwargs):
        shown.append(sum(len(t.x) for t in fig.data if t.mode == "markers"))
        return real_render(fig, **kwargs)

    monkeypatch.setattr(comparisons_tab, "render_true_scale_chart", recording_render)
    at = AppTest.from_function(
        _wordless_comparisons_app,
        kwargs={"axes": ("order_in_trial", "word_id") if on_chart else ("x", "y")},
    ).run(timeout=60)
    assert not at.exception, at.exception
    infos = [i.value for i in at.info]
    if on_chart:
        assert shown and all(points > 0 for points in shown), shown
        assert not any("no word boxes" in i for i in infos)
    else:
        assert not shown
        assert any("no word boxes" in i for i in infos)


def _recorded_panels(monkeypatch):
    from scanpath_studio.ui import comparisons_tab, tabs

    built, ranges = [], []
    real_make = tabs.make_scanpath_figure
    real_render = comparisons_tab.render_true_scale_chart

    def recording_make(words, fix, **kwargs):
        built.append((kwargs["x_field"], kwargs["y_field"]))
        return real_make(words, fix, **kwargs)

    def recording_render(fig, **kwargs):
        ranges.append(fig.layout.xaxis.range)
        return real_render(fig, **kwargs)

    monkeypatch.setattr(tabs, "make_scanpath_figure", recording_make)
    monkeypatch.setattr(comparisons_tab, "render_true_scale_chart", recording_render)
    return built, ranges


def test_a_computed_elapsed_axis_stays_a_chart_in_the_grid(monkeypatch):
    """Elapsed seconds are computed from the onsets, never a column, and still
    count as the frame's field."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.figures import chart_axes

    built, _ = _recorded_panels(monkeypatch)
    at = AppTest.from_function(
        _wordless_comparisons_app,
        kwargs={"axes": (chart_axes.ELAPSED, "word_id"), "clock": True},
    ).run(timeout=60)
    assert not at.exception, at.exception
    assert built and set(built) == {(chart_axes.ELAPSED, "word_id")}


def test_an_absolute_clock_keeps_each_panels_own_range(monkeypatch):
    from streamlit.testing.v1 import AppTest

    _, ranges = _recorded_panels(monkeypatch)
    at = AppTest.from_function(
        _wordless_comparisons_app,
        kwargs={"axes": ("timestamp_ms", "word_id"), "clock": True},
    ).run(timeout=60)
    assert not at.exception, at.exception
    # Each panel spans its own reading, not the 3,000,000 ms between readers.
    assert ranges and all(abs(r[1] - r[0]) < 10_000 for r in ranges), ranges


@pytest.mark.parametrize(
    ("state", "drawn"),
    [
        ({}, True),
        ({"global_x_field": "order_in_trial", "global_y_field": "word_id"}, False),
        ({"global_x_field": "order_in_trial", "global_y_field": "x"}, True),
        ({"global_x_field": "y", "global_y_field": "word_id"}, True),
        (
            {
                "global_x_field": "order_in_trial",
                "global_y_field": "word_id",
                "single_animate": True,
            },
            True,
        ),
    ],
)
def test_the_figure_draws_positions_on_the_screen_a_screen_axis_or_the_replay(
    state, drawn
):
    from scanpath_studio.ui.data_page import figure_draws_positions

    assert figure_draws_positions(state) is drawn


def _wordless_api_frames():
    from scanpath_studio import api

    fixations = pd.DataFrame(
        {
            "reader": ["r1"] * 3 + ["r2"] * 2,
            "item": ["t"] * 5,
            "word": [0, 2, 1, 0, 1],
            "dur": [200.0, 180.0, 220.0, 150.0, 160.0],
        }
    )
    schema = dict(participant="reader", trial="item", word_id="word", duration="dur")
    return api.load_scanpath_data(
        None, fixations, fixation_schema=schema, names="canonical"
    )


def test_the_api_draws_a_fixations_only_dataset_on_a_reading_chart():
    from scanpath_studio import api

    words, fixations = _wordless_api_frames()
    chart = dict(x_field="word_id", y_field="order_in_trial")
    fig = api.plot_scanpath(words, fixations, "r1", "t", **chart)
    assert sorted(_points(fig)) == [0, 1, 2]
    pair = api.compare_scanpaths(words, fixations, ("r1", "t"), ("r2", "t"), **chart)
    assert sorted(_points(pair)) == [0, 0, 1, 1, 2]
    # The screen view still needs positions it can't have.
    with pytest.raises(ValueError, match="no usable coordinates"):
        api.plot_scanpath(words, fixations, "r1", "t")


def _points(fig) -> list:
    return [
        value
        for trace in fig.data
        if trace.mode == "markers" and trace.x is not None
        for value in trace.x
    ]


def _figures_shown(monkeypatch) -> list:
    from scanpath_studio.ui import comparisons_tab

    shown = []
    real_render = comparisons_tab.render_true_scale_chart

    def recording_render(fig, **kwargs):
        shown.append((kwargs["key"], fig))
        return real_render(fig, **kwargs)

    monkeypatch.setattr(comparisons_tab, "render_true_scale_chart", recording_render)
    return shown


def _overlay_app(app, kwargs=None, **session):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.shared.session_keys import MULTI_VIEW

    at = AppTest.from_function(app, kwargs=kwargs or {})
    at.session_state[MULTI_VIEW] = "Overlay"
    for key, value in session.items():
        at.session_state[key] = value
    return at.run(timeout=60)


def test_the_overlay_draws_the_selected_trial_and_the_pages_matches_on_one_chart(
    monkeypatch,
):
    from scanpath_studio.figures.plots import overlay_reading_color

    shown = _figures_shown(monkeypatch)
    at = _overlay_app(_chart_comparisons_app, trial_chip_fields=["participant_id"])
    assert not at.exception, at.exception
    # One figure, not a grid of panels.
    ((key, fig),) = shown
    assert key == "multi_overlay"
    named = [t for t in fig.data if t.showlegend]
    assert named[0].name == "p0 (selected)"
    assert len(named) == 4  # the selected trial and its three matches
    colors = [overlay_reading_color(i) for i in range(4)]
    assert [t.marker.color for t in named] == colors
    # Each reading's own connecting line, in its colour.
    lines = [t for t in fig.data if t.name == "Fixation sequence"]
    assert [t.line.color for t in lines] == colors
    # The chip table names each row in the colour its reading is drawn in.
    (table,) = _chip_tables(at)
    assert all(color in table for color in colors)


def test_the_overlay_on_the_screen_draws_readings_of_one_text_over_its_words(
    monkeypatch,
):
    shown = _figures_shown(monkeypatch)
    at = _overlay_app(_lookalike_comparisons_app)
    assert not at.exception, at.exception
    ((key, fig),) = shown
    assert key == "multi_overlay"
    assert len([t for t in fig.data if t.showlegend]) == 4
    assert not at.info


def _two_texts_app(axes=("x", "y")) -> None:
    """Readers of two texts who share a condition."""
    from scanpath_studio.ui import comparisons_tab
    from tests.test_mode_parity import _viz
    from tests.test_multiple_comparison_ui import _lookalike_frames

    words, fixations = _lookalike_frames()
    fixations["word_id"] = fixations["fixation_id"]
    # A condition the selected reader shares with two others, one of whom
    # read another text.
    fixations["condition"] = "c"
    fixations.loc[fixations["participant_id"] == "p1 · t1", "condition"] = "d"
    fixations.loc[fixations["participant_id"] == "p9", "text_id"] = "other"
    comparisons_tab.render_multiple_comparison_tab(
        comparisons_tab.SelectedReading(
            "p0",
            "base",
            words[words["participant_id"] == "p0"],
            fixations[fixations["participant_id"] == "p0"],
        ),
        comparisons_tab.ComparisonPool(words, fixations),
        screen=comparisons_tab.PanelScreen(400, 200, 14, "Arial"),
        viz_settings={**_viz(), "x_field": axes[0], "y_field": axes[1]},
    )


def test_a_screen_overlay_of_two_texts_shows_the_grid_and_says_why(monkeypatch):
    shown = _figures_shown(monkeypatch)
    at = _overlay_app(_two_texts_app, multi_gen_col="condition")
    assert not at.exception, at.exception
    assert any("needs readings of the same text" in i.value for i in at.info)
    assert not next(s for s in at.slider if s.label == "Columns").disabled
    assert shown and all(key != "multi_overlay" for key, _fig in shown)


def test_a_word_axis_overlay_of_two_texts_says_what_it_lines_up(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.shared.session_keys import MULTI_VIEW

    shown = _figures_shown(monkeypatch)
    at = AppTest.from_function(
        _two_texts_app, kwargs={"axes": ("order_in_trial", "word_id")}
    )
    at.session_state[MULTI_VIEW] = "Overlay"
    at.session_state["multi_gen_col"] = "condition"
    at.run(timeout=60)
    assert not at.exception, at.exception
    assert [key for key, _fig in shown] == ["multi_overlay"]
    assert any("different texts" in w.value for w in at.warning)


def test_the_grid_is_the_default_view(monkeypatch):
    shown = _figures_shown(monkeypatch)
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_chart_comparisons_app).run(timeout=60)
    assert not at.exception, at.exception
    assert len(shown) == 3 and all(key != "multi_overlay" for key, _f in shown)


def test_an_overlay_of_more_readings_than_colours_is_refused():
    from scanpath_studio.figures.plots import (
        OVERLAY_MAX_READINGS,
        make_readings_overlay_figure,
    )

    _words, fix = _lookalike_frames()
    with pytest.raises(ValueError, match="at most"):
        make_readings_overlay_figure(
            _words.iloc[:0],
            [(str(i), fix) for i in range(OVERLAY_MAX_READINGS + 1)],
            canvas_width=400,
            canvas_height=200,
            base_font_size=14,
        )


def test_the_overlay_times_each_reading_from_its_own_first_fixation(monkeypatch):
    """Elapsed seconds are computed, never a column: the overlay computes them
    per reading, as the grid and Compare do."""
    from scanpath_studio.figures import chart_axes

    shown = _figures_shown(monkeypatch)
    at = _overlay_app(
        _wordless_comparisons_app,
        kwargs={"axes": (chart_axes.ELAPSED, "word_id"), "clock": True},
    )
    assert not at.exception, at.exception
    ((key, fig),) = shown
    assert key == "multi_overlay"
    named = [t for t in fig.data if t.showlegend]
    # Every reading starts at zero, though they were recorded far apart.
    assert all(min(t.x) == 0 for t in named), [list(t.x) for t in named]


def test_the_overlay_on_the_session_clock_shows_the_grid_and_says_why(monkeypatch):
    shown = _figures_shown(monkeypatch)
    at = _overlay_app(
        _wordless_comparisons_app,
        kwargs={"axes": ("timestamp_ms", "word_id"), "clock": True},
    )
    assert not at.exception, at.exception
    assert any("session clock" in i.value for i in at.info)
    assert shown and all(key != "multi_overlay" for key, _fig in shown)


_REVERSALS = [(False, False), (True, False), (False, True)]


@pytest.mark.parametrize(("reverse_x", "reverse_y"), _REVERSALS)
@pytest.mark.parametrize("typed", [None, (0.0, 9.0)])
@pytest.mark.parametrize("y_field", ["y", "fixation_id"])
def test_the_overlay_runs_its_axes_as_one_trials_chart_does(
    reverse_x, reverse_y, typed, y_field
):
    from scanpath_studio.figures.plots import (
        make_readings_overlay_figure,
        make_scanpath_figure,
    )

    options = dict(
        canvas_width=400,
        canvas_height=200,
        base_font_size=14,
        x_field="order_in_trial",
        y_field=y_field,
        reverse_x_axis=reverse_x,
        reverse_y_axis=reverse_y,
        chart_x_range=typed,
        chart_y_range=typed,
    )
    readings = _two_readings()
    one = make_scanpath_figure(pd.DataFrame(), readings[0][1], **options)
    overlay = make_readings_overlay_figure(pd.DataFrame(), readings, **options)
    # The two readings lie on the same orders and positions, so the limits agree.
    assert overlay.layout.xaxis.range == pytest.approx(one.layout.xaxis.range)
    assert overlay.layout.yaxis.range == pytest.approx(one.layout.yaxis.range)
    assert (one.layout.xaxis.range[0] > one.layout.xaxis.range[1]) == reverse_x


def _reversed_grid_app(**settings) -> None:
    from scanpath_studio.ui import comparisons_tab
    from tests.test_mode_parity import _viz
    from tests.test_multiple_comparison_ui import _lookalike_frames

    words, fixations = _lookalike_frames()
    comparisons_tab.render_multiple_comparison_tab(
        comparisons_tab.SelectedReading(
            "p0",
            "base",
            words[words["participant_id"] == "p0"],
            fixations[fixations["participant_id"] == "p0"],
        ),
        comparisons_tab.ComparisonPool(words, fixations),
        screen=comparisons_tab.PanelScreen(400, 200, 14, "Arial"),
        viz_settings={
            **_viz(),
            "x_field": "order_in_trial",
            "y_field": "fixation_id",
            **settings,
        },
    )


@pytest.mark.parametrize("view", ["Grid", "Overlay"])
@pytest.mark.parametrize(("reverse_x", "reverse_y"), _REVERSALS)
def test_comparisons_follow_the_reverse_axis_switches(
    monkeypatch, view, reverse_x, reverse_y
):
    from scanpath_studio.shared.session_keys import MULTI_VIEW

    shown = _figures_shown(monkeypatch)
    at = _overlay_app(
        _reversed_grid_app,
        kwargs={"reverse_x_axis": reverse_x, "reverse_y_axis": reverse_y},
        **{MULTI_VIEW: view},
    )
    assert not at.exception, at.exception
    assert len(shown) == (1 if view == "Overlay" else 3)
    for _key, fig in shown:
        x, y = fig.layout.xaxis.range, fig.layout.yaxis.range
        assert (x[0] > x[1], y[0] > y[1]) == (reverse_x, reverse_y)


def test_typed_limits_stand_in_every_grid_panel(monkeypatch):
    from scanpath_studio.shared.session_keys import MULTI_VIEW

    shown = _figures_shown(monkeypatch)
    at = _overlay_app(
        _reversed_grid_app,
        kwargs={"chart_x_range": (0.0, 9.0), "reverse_x_axis": True},
        **{MULTI_VIEW: "Grid"},
    )
    assert not at.exception, at.exception
    assert [tuple(fig.layout.xaxis.range) for _key, fig in shown] == [(9.0, 0.0)] * 3


def _two_readings():
    _words, fix = _lookalike_frames()
    first = fix[fix["participant_id"] == "p0"].assign(metric=[0.0, 1.0])
    second = fix[fix["participant_id"] == "p9"].assign(metric=[200.0, 300.0])
    return [("Selected", first), ("Other", second)]


def test_a_numeric_colour_is_one_scale_across_the_overlay():
    from scanpath_studio.figures.plots import make_readings_overlay_figure

    fig = make_readings_overlay_figure(
        pd.DataFrame(),
        _two_readings(),
        canvas_width=400,
        canvas_height=200,
        base_font_size=14,
        x_field="order_in_trial",
        y_field="fixation_id",
        color_by="metric",
    )
    scales = {
        (t.marker.cmin, t.marker.cmax)
        for t in fig.data
        if t.showlegend and t.marker.cmin is not None
    }
    assert scales == {(0.0, 300.0)}


def test_each_reading_keeps_its_legend_entry_with_fixations_hidden():
    from scanpath_studio.figures.plots import make_readings_overlay_figure

    fig = make_readings_overlay_figure(
        pd.DataFrame(),
        _two_readings(),
        canvas_width=400,
        canvas_height=200,
        base_font_size=14,
        x_field="order_in_trial",
        y_field="fixation_id",
        show_fixations=False,
    )
    assert [t.name for t in fig.data if t.showlegend] == ["Selected", "Other"]


def test_convergence_follows_the_fixations_not_their_sums():
    """Two fixations trade x positions: every sum stays the same, the words
    read change, and so do the curves."""
    from scanpath_studio.analysis.similarity import nld_by_fixation_index, nld_by_time
    from tests.synthetic_data import make_synthetic_fixations, make_synthetic_words

    words = make_synthetic_words()
    fix = make_synthetic_fixations()
    swapped = fix.copy()
    swapped.loc[[0, len(fix) - 1], "x"] = fix.loc[[len(fix) - 1, 0], "x"].to_numpy()
    _scores(_c_convergence, fix, words, {"m": fix}, card=("curves", "Curves"))
    by_fixation, by_time = _scores(
        _c_convergence, swapped, words, {"m": fix}, card=("curves", "Curves")
    )
    assert by_fixation == {"m": nld_by_fixation_index(swapped, fix, words)}
    assert by_time == {"m": nld_by_time(swapped, fix, words)}
    assert by_fixation["m"][1][0] == 1.0


def _pool_app() -> None:
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui import comparisons_tab
    from tests.test_mode_parity import _viz
    from tests.test_multiple_comparison_ui import _lookalike_frames

    words, fixations = _lookalike_frames()
    if st.session_state.get("wider_pool"):
        # A reading of another text joins the pool: it matches nothing here.
        base = fixations["participant_id"] == "p0"
        fixations = pd.concat(
            [fixations, fixations[base].assign(participant_id="p9", text_id="other")]
        )
        base = words["participant_id"] == "p0"
        words = pd.concat(
            [words, words[base].assign(participant_id="p9", text_id="other")]
        )
    comparisons_tab.render_multiple_comparison_tab(
        comparisons_tab.SelectedReading(
            "p0",
            "base",
            words[words["participant_id"] == "p0"],
            fixations[fixations["participant_id"] == "p0"],
        ),
        comparisons_tab.ComparisonPool(words, fixations),
        screen=comparisons_tab.PanelScreen(400, 200, 14, "Arial"),
        viz_settings=_viz(),
    )


def test_a_filter_that_keeps_the_page_keeps_its_scores(monkeypatch):
    """The pool changes, the matches and the selected reading don't: the
    similarity table and the curves are not worked out again."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import comparisons_tab

    worked: list[str] = []
    table, by_time = (
        comparisons_tab.compute_similarity_table,
        comparisons_tab.nld_by_time,
    )
    monkeypatch.setattr(
        comparisons_tab,
        "compute_similarity_table",
        lambda *args: worked.append("table") or table(*args),
    )
    monkeypatch.setattr(
        comparisons_tab,
        "nld_by_time",
        lambda *args: worked.append("curve") or by_time(*args),
    )
    comparisons_tab._c_similarity_table.clear()
    comparisons_tab._c_convergence.clear()
    at = AppTest.from_function(_pool_app).run(timeout=60)
    assert not at.exception, at.exception
    assert any(m.value == "#### Convergence" for m in at.markdown)
    assert worked == ["table", "curve", "curve", "curve"]
    at.session_state["wider_pool"] = True
    at.run(timeout=60)
    assert not at.exception, at.exception
    assert any(m.value == "#### Convergence" for m in at.markdown)
    assert worked == ["table", "curve", "curve", "curve"]


def test_same_text_is_not_offered_when_text_ids_are_only_trial_ids():
    """With no Text ID mapped, ``text_id`` holds each trial's own id: readings
    that share it may have read different texts, so nothing matches by it."""
    from scanpath_studio.dataio.column_names import ColumnNames
    from scanpath_studio.dataio.data import TEXT_ID_MAPPED
    from scanpath_studio.ui.comparisons_tab import (
        _MATCH_SAME_PARTICIPANT,
        _MATCH_SAME_TEXT,
        _match_options,
    )

    fix = _gen_fixations().assign(**{TEXT_ID_MAPPED: False})
    opts = _match_options(fix, ColumnNames({}))
    assert _MATCH_SAME_TEXT not in opts
    assert _MATCH_SAME_PARTICIPANT not in opts
    assert "model" in opts
