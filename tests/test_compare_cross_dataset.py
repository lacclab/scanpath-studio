"""Comparing scanpaths across two datasets.

The regression this file exists for: two corpora can hold the
same ``(participant_id, trial_id)``, and the comparison builder slices its frame
by exactly that pair — so an un-namespaced merge renders *the wrong scanpath*,
silently and plausibly. Everything else here (per-panel geometry, the column
union, the overlay gate) guards a correct-looking figure that would be lying
about its own geometry.
"""

from __future__ import annotations

import warnings
from dataclasses import replace

import pandas as pd
import pytest

from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
from scanpath_studio.dataio.trial_filters import Participants, TrialFilters
from scanpath_studio.figures.plots import FigureSettings, make_comparison_figure
from scanpath_studio.ui import tabs
from scanpath_studio.ui.data_source import SecondaryDataset
from tests.conftest import editor_key

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


def _words(participant: str, trial: str, *, x0: float = 100.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": [participant] * 3,
            "trial_id": [trial] * 3,
            "text_id": ["t1"] * 3,
            "word_id": [0, 1, 2],
            "text": ["the", "quick", "fox"],
            "x": [x0, x0 + 100, x0 + 200],
            "y": [50.0, 50.0, 50.0],
            "width": [90.0, 90.0, 90.0],
            "height": [40.0, 40.0, 40.0],
        }
    )


def _fixations(participant: str, trial: str, *, y: float = 70.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": [participant] * 3,
            "trial_id": [trial] * 3,
            "text_id": ["t1"] * 3,
            "x": [120.0, 220.0, 320.0],
            "y": [y, y, y],
            "duration_ms": [200.0, 250.0, 180.0],
            "timestamp_ms": [0.0, 200.0, 450.0],
            "order_in_trial": [1, 2, 3],
            "word_id": [0, 1, 2],
        }
    )


class TestQualifyForCompare:
    def test_leaves_the_source_frame_untouched(self):
        frame = _fixations("p1", "t1")
        before = frame.copy()
        tabs._qualify_for_compare(frame, "PoTeC")
        pd.testing.assert_frame_equal(frame, before)

    def test_ids_collide_before_and_not_after(self):
        a = _fixations("p1", "t1")
        b = _fixations("p1", "t1")
        assert set(a["participant_id"]) == set(b["participant_id"])
        qualified = tabs._qualify_for_compare(b, "PoTeC")
        assert set(a["participant_id"]).isdisjoint(set(qualified["participant_id"]))
        assert set(qualified["dataset"]) == {"PoTeC"}
        assert qualified["participant_id"].iloc[0] == tabs._qualified_participant(
            "PoTeC", "p1"
        )

    def test_an_empty_frame_passes_through(self):
        empty = _fixations("p1", "t1").iloc[0:0]
        assert tabs._qualify_for_compare(empty, "PoTeC").empty

    def test_the_two_intended_trials_render_when_the_ids_collide(self):
        """Two corpora that share an id pair still draw two scanpaths.

        Both datasets hold ``(p1, t1)``. Without namespacing the builder would
        slice the *same* rows twice and draw one scanpath as if it were two —
        wrong, and completely plausible on screen.
        """
        words_a, fix_a = _words("p1", "t1"), _fixations("p1", "t1", y=70.0)
        words_b = tabs._qualify_for_compare(_words("p1", "t1"), "PoTeC")
        fix_b = tabs._qualify_for_compare(_fixations("p1", "t1", y=300.0), "PoTeC")

        merged_words = pd.concat([words_a, words_b])
        merged_fix = pd.concat([fix_a, fix_b])
        fig = make_comparison_figure(
            merged_words,
            merged_fix,
            ("p1", "t1"),
            (tabs._qualified_participant("PoTeC", "p1"), "t1"),
            settings=FigureSettings(
                canvas_width=1000,
                canvas_height=800,
                base_font_size=16,
                layout="stacked",
            ),
        )
        # Panel A's fixations sit at y=70, panel B's at y=300. Asserting each
        # *panel* holds only its own is what makes this a real regression test:
        # without namespacing both slices match all six rows, so both panels draw
        # both scanpaths — and a "both values are somewhere in the figure" check
        # would pass on the bug.
        per_trace = [
            {round(float(y)) for y in trace.y if y is not None}
            for trace in fig.data
            if getattr(trace, "y", None) is not None and len(trace.y)
        ]
        assert {70} in per_trace, per_trace
        assert {300} in per_trace, per_trace
        assert {70, 300} not in per_trace, "a panel drew both scanpaths"


class TestAlignCompareColumns:
    def test_union_preserved_and_intersection_reported(self):
        a = _fixations("p1", "t1").assign(gpt2_surprisal=[1.0, 2.0, 3.0])
        b = _fixations("p2", "t2").assign(word_length=[3, 5, 3])
        a_out, b_out, shared = tabs._align_compare_columns(a, b)

        assert list(a_out.columns) == list(b_out.columns)
        assert {"gpt2_surprisal", "word_length"} <= set(a_out.columns)
        # Only columns numeric in BOTH frames may colour a cross-dataset figure.
        assert "duration_ms" in shared
        assert "gpt2_surprisal" not in shared and "word_length" not in shared

    def test_a_category_both_corpora_carry_is_shared(self):
        """Compare colours by a category too, so one both sides carry as text
        may colour a cross-dataset figure; one numeric on a side only may not."""
        a = _fixations("p1", "t1").assign(eye=["L", "R", "L"], mixed=[1, 2, 3])
        b = _fixations("p2", "t2").assign(eye=["R", "R", "L"], mixed=["a", "b", "c"])
        _, _, shared = tabs._align_compare_columns(a, b)
        assert "eye" in shared
        assert "mixed" not in shared

    def test_concat_of_disjoint_frames_does_not_warn(self):
        a = _fixations("p1", "t1").assign(only_a=[1, 2, 3])
        b = _fixations("p2", "t2").assign(only_b=[4, 5, 6])
        a_out, b_out, _ = tabs._align_compare_columns(a, b)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            merged = pd.concat([a_out, b_out])
        assert len(merged) == 6
        assert merged["only_a"].isna().sum() == 3

    def test_identical_frames_are_returned_unchanged(self):
        a, b = _fixations("p1", "t1"), _fixations("p2", "t2")
        a_out, b_out, _ = tabs._align_compare_columns(a, b)
        # No reindex when the columns already match — same objects, no copy.
        assert a_out is a and b_out is b


class TestPerPanelGeometry:
    def _figure(self, *, canvas_b=None):
        words = pd.concat([_words("p1", "t1"), _words("p2", "t2")])
        fixations = pd.concat([_fixations("p1", "t1"), _fixations("p2", "t2")])
        return make_comparison_figure(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            settings=FigureSettings(
                canvas_width=1000,
                canvas_height=800,
                base_font_size=16,
                layout="side_by_side",
                canvas_b=canvas_b,
                fit_to_monitor=True,
            ),
        )

    def test_canvas_b_gives_the_second_panel_its_own_axis_range(self):
        same = self._figure()
        differing = self._figure(canvas_b=(2560, 1440))
        # Panel A is untouched; only panel B's x-axis follows the second monitor.
        assert same.layout.xaxis.range == differing.layout.xaxis.range
        assert same.layout.xaxis2.range != differing.layout.xaxis2.range
        assert differing.layout.xaxis2.range[1] == pytest.approx(2560)

    def test_label_font_scales_differ_between_panels_on_different_screens(self):
        differing = self._figure(canvas_b=(2560, 1440))
        label_sizes = [
            float(trace.textfont.size)
            for trace in differing.data
            if getattr(trace, "name", "") == "words" and trace.textfont.size
        ]
        assert len(label_sizes) == 2
        # B's words are drawn on a wider screen fitted into the same panel, so
        # they must come out at a different on-screen size than A's.
        assert label_sizes[0] != label_sizes[1]

    def test_same_dataset_figure_is_unchanged_by_the_new_fields(self):
        """`canvas_b=None` must be a true no-op — every same-dataset comparison."""
        before = self._figure()
        after = self._figure(canvas_b=None)
        assert before.to_json() == after.to_json()


class TestSecondaryDatasetShape:
    def test_snapshot_travels_with_the_dataset(self):
        source = SecondaryDataset(
            name="PoTeC",
            words=_words("r1", "b0"),
            fixations=_fixations("r1", "b0"),
            combos=pd.DataFrame(),
            setup=SetupSnapshot(
                canvas_width=1680,
                canvas_height=1050,
                screen_provenance=Provenance.MEASURED,
            ),
        )
        assert source.setup.canvas == (1680, 1050)
        assert source.setup.screen_provenance is Provenance.MEASURED


def _overlay_gate_app():
    """Drive the REAL gate (`tabs._compare_setups`) over three pairs.

    Deliberately not a re-implementation of the resolve: an inline copy of the
    rule passes even when the shipped code stops agreeing with it.
    """
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
    from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY
    from scanpath_studio.ui.tabs import _compare_setups

    st.session_state["single_compare_layout"] = "Overlay"
    st.session_state[COMPARE_SOURCE_KEY] = "PoTeC"

    # `AppTest.from_function` re-executes this body in a fresh module, so the
    # file-level `_words` / `_fixations` helpers are not in scope here.
    words = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "word_id": [0, 1, 2],
            "text": ["the", "quick", "fox"],
            "x": [100.0, 200.0, 300.0],
            "y": [50.0, 50.0, 50.0],
            "width": [90.0, 90.0, 90.0],
            "height": [40.0, 40.0, 40.0],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "x": [120.0, 220.0, 320.0],
            "y": [70.0, 70.0, 70.0],
            "duration_ms": [200.0, 250.0, 180.0],
            "timestamp_ms": [0.0, 200.0, 450.0],
            "order_in_trial": [1, 2, 3],
        }
    )
    cases = {
        # Same dataset — one corpus is one screen, so always comparable.
        "same_dataset": None,
        "same_screen": SetupSnapshot(
            canvas_width=1920,
            canvas_height=1080,
            screen_provenance=Provenance.MEASURED,
        ),
        "other_screen": SetupSnapshot(
            canvas_width=1680,
            canvas_height=1050,
            screen_provenance=Provenance.MEASURED,
        ),
        "unknown_screen": SetupSnapshot(
            canvas_width=1920,
            canvas_height=1080,
            screen_provenance=Provenance.ASSUMED,
        ),
    }
    for name, setup_b in cases.items():
        meta = (
            None
            if setup_b is None
            else {"dataset": "PoTeC", "setup": setup_b, "words": words}
        )
        comparable, reason = _compare_setups(meta, words, fixations, 1920, 1080)
        layout = "overlay" if comparable else "side_by_side"
        st.session_state[f"_gate_{name}"] = (comparable, reason, layout)
    # B from another dataset that reports no screen at all.
    st.session_state["_gate_no_screen"] = _compare_setups(
        {"dataset": "PoTeC", "setup": None, "words": words},
        words,
        fixations,
        1920,
        1080,
    )


class TestOverlayGate:
    """Overlay across datasets iff they share a known screen."""

    @staticmethod
    def _run():
        at = AppTest.from_function(_overlay_gate_app)
        at.run()
        assert not at.exception, at.exception
        return at

    def test_same_dataset_is_always_comparable(self):
        comparable, reason, layout = self._run().session_state["_gate_same_dataset"]
        assert comparable is True
        assert reason == ""
        assert layout == "overlay"

    def test_same_screen_cross_dataset_now_overlays_silently(self):
        """Two datasets on one known screen overlay, with no note.

        Silent on purpose: it is the control for the cautioned case below.
        """
        comparable, note, layout = self._run().session_state["_gate_same_screen"]
        assert comparable is True
        assert note == ""
        assert layout == "overlay"

    def test_differing_screens_still_resolve_to_a_split_layout(self):
        at = self._run()
        comparable, reason, layout = at.session_state["_gate_other_screen"]
        assert comparable is False
        assert "1680" in reason and "1050" in reason
        assert layout == "side_by_side"
        # Resolve, don't rewrite: switching back to a same-dataset pair has to
        # restore the user's Overlay choice.
        assert at.session_state["single_compare_layout"] == "Overlay"

    def test_a_matching_canvas_the_corpus_never_recorded_still_overlays(self):
        """Allowed with a caveat, not refused.

        The motivating case is two OneStop regimes: same 2560x1440, both
        ASSUMED because the corpus records no screen. Refusing there would block
        exactly the comparison the feature exists for.
        """
        comparable, note, layout = self._run().session_state["_gate_unknown_screen"]
        assert comparable is True
        assert layout == "overlay"
        assert note, "an unrecorded screen must still be disclosed"

    def test_a_dataset_that_reports_no_screen_is_refused_with_the_reason_only(self):
        """The reason does not end with the static figure's fallback ("They are
        shown side by side instead."): the animated warning shows only A, and
        would quote a layout it never drew. The fallback is the caller's to say."""
        comparable, reason = self._run().session_state["_gate_no_screen"]
        assert comparable is False
        assert "doesn't record its screen" in reason
        assert "side by side" not in reason


class TestCompareStimulusSource:
    """Whose word boxes an overlay draws.

    Two datasets' AOIs only coincide if the text is identical, so an overlay
    across corpora can end up with two offset sets of rectangles under two
    traces. The picker leaves the choice to the user; what is pinned here is
    that choosing a side drops only the *stimulus* layer, never that side's
    scanpath.
    """

    @staticmethod
    def _figure(compare_stimulus: str):
        words = pd.concat(
            [_words("p1", "t1", x0=100.0), _words("p2", "t2", x0=400.0)],
            ignore_index=True,
        )
        fixations = pd.concat(
            [_fixations("p1", "t1", y=70.0), _fixations("p2", "t2", y=90.0)],
            ignore_index=True,
        )
        return make_comparison_figure(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            settings=FigureSettings(
                canvas_width=1920,
                canvas_height=1080,
                base_font_size=16,
                layout="overlay",
                show_word_boxes=True,
                show_text=True,
                compare_stimulus=compare_stimulus,
            ),
        )

    @staticmethod
    def _box_lefts(fig) -> set:
        """x0 of every word-box shape, rounded — identifies which side drew it."""
        return {
            round(float(shape.x0))
            for shape in fig.layout.shapes
            if (shape.name or "").startswith("__sps_layer:word_boxes")
        }

    @staticmethod
    def _label_traces(fig) -> int:
        return sum(1 for trace in fig.data if trace.name == "words")

    def test_both_draws_each_side(self):
        fig = self._figure("both")
        lefts = self._box_lefts(fig)
        assert 100 in lefts and 400 in lefts
        assert self._label_traces(fig) == 2

    def test_a_only_drops_bs_boxes_and_labels(self):
        fig = self._figure("a")
        lefts = self._box_lefts(fig)
        assert 100 in lefts
        assert 400 not in lefts
        assert self._label_traces(fig) == 1

    def test_b_only_is_the_mirror(self):
        fig = self._figure("b")
        lefts = self._box_lefts(fig)
        assert 400 in lefts
        assert 100 not in lefts
        assert self._label_traces(fig) == 1

    def test_choosing_a_side_keeps_both_scanpaths(self):
        """The stimulus layer is what gets dropped — never a reading."""
        for mode in ("both", "a", "b"):
            fig = self._figure(mode)
            ys = {
                round(float(y))
                for trace in fig.data
                for y in (trace.y if trace.y is not None else ())
                if y is not None
            }
            assert 70 in ys, f"scanpath A vanished under compare_stimulus={mode!r}"
            assert 90 in ys, f"scanpath B vanished under compare_stimulus={mode!r}"

    def test_default_is_both_so_existing_figures_are_unchanged(self):
        assert (
            FigureSettings(
                canvas_width=1920, canvas_height=1080, base_font_size=16
            ).compare_stimulus
            == "both"
        )


class TestRestoredSetupCannotInventAMonitor:
    """A restored setup must not invent a measured monitor.

    `tabs._build_studio_config` writes `experimental_setup` **without** a canvas
    (that lives in the sibling `canvas_px`). Feeding that section straight to
    `SetupSnapshot.from_dict(..., fallback=SetupSnapshot())` fills 2560x1440 from
    the class default — and if the file's provenance says `measured`, the wizard
    would pre-answer the screen step with a measured monitor nobody measured.
    """

    def test_a_section_without_a_canvas_does_not_pre_answer_the_screen(self):
        import streamlit as st

        from scanpath_studio.ui import wizard

        st.session_state["_wizard_restored_setup"] = {
            "monitor_width_mm": 500.0,
            "viewing_distance_mm": 700.0,
            "screen_provenance": "measured",
            "geometry_provenance": "measured",
            "text_provenance": "assumed",
        }
        answerable = wizard._restored_setup_answerable_groups()
        assert "screen" not in answerable, (
            "a file that never stated a canvas must not pre-answer the screen"
        )
        # The groups it *did* state are still pre-answered — the point is not to
        # re-ask everything, only what the file cannot honestly answer.
        assert {"geometry", "text"} <= answerable

    def test_a_section_carrying_a_canvas_still_pre_answers(self):
        import streamlit as st

        from scanpath_studio.ui import wizard

        st.session_state["_wizard_restored_setup"] = {
            "canvas_width": 1920,
            "canvas_height": 1080,
            "screen_provenance": "measured",
        }
        assert "screen" in wizard._restored_setup_answerable_groups()


def _arrived_provenance_app():
    """A link's `setup_prov` badge must be *shown*, not just parsed and parked."""
    import streamlit as st

    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
    from scanpath_studio.shared.session_keys import SETUP_PROVENANCE_STATE_KEY
    from scanpath_studio.ui.dataset_editor import (
        _render_arrived_provenance_note,
    )

    st.session_state[SETUP_PROVENANCE_STATE_KEY] = {
        "screen": "assumed",
        "geometry": "assumed",
        "text": "measured",
    }
    # This session resolved a *measured* screen — the sender's was assumed.
    _render_arrived_provenance_note(
        SetupSnapshot(
            screen_provenance=Provenance.MEASURED,
            geometry_provenance=Provenance.ASSUMED,
            text_provenance=Provenance.MEASURED,
        )
    )


def _matching_provenance_app():
    import streamlit as st

    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
    from scanpath_studio.shared.session_keys import SETUP_PROVENANCE_STATE_KEY
    from scanpath_studio.ui.dataset_editor import (
        _render_arrived_provenance_note,
    )

    st.session_state[SETUP_PROVENANCE_STATE_KEY] = {"screen": "measured"}
    _render_arrived_provenance_note(
        SetupSnapshot(screen_provenance=Provenance.MEASURED)
    )


class TestArrivedProvenanceIsShown:
    """The `setup_prov` badge exists so a recipient can tell a measured monitor
    from one the app assumed. Parsing it into session state achieves nothing on
    its own — the Data Inspection table is derived from the *recipient's* source,
    so the badge has to be rendered where it disagrees."""

    def test_a_differing_badge_is_surfaced(self):
        at = AppTest.from_function(_arrived_provenance_app)
        at.run()
        assert not at.exception, at.exception
        captions = " ".join(c.value for c in at.caption)
        assert "shared from a setup recorded differently" in captions
        assert "Assumed" in captions
        # Only the groups that actually differ are named.
        assert "Screen" in captions or "screen" in captions

    def test_a_matching_badge_is_silent(self):
        at = AppTest.from_function(_matching_provenance_app)
        at.run()
        assert not at.exception, at.exception
        assert [c.value for c in at.caption] == []


def _orphan_compare_params_app():
    """Build a Share link with the compare-view keys set but no comparison."""
    import streamlit as st

    from scanpath_studio.ui.url_state import _build_share_query

    # Both widgets carry `persist_state="session"`, so these survive long after
    # Compare was switched off — which is precisely the situation under test.
    st.session_state["single_compare_layout"] = "Stacked"
    st.session_state["single_compare_stimulus"] = "B"
    selection = {"participant_id": "p1", "trial_id": "t1"}
    if st.session_state.get("_with_comparison"):
        selection["compare"] = {"participant_id": "p2", "trial_id": "t2"}
    st.session_state["_share_selection"] = selection
    from urllib.parse import parse_qs

    query, _ = _build_share_query("Bundled demo")
    st.session_state["_params"] = parse_qs(query)


class TestCompareParamsOnlyTravelWithAComparison:
    """`cmp_layout`/`cmp_stimulus` describe a comparison, so they need one.

    They ride the generic `_SHARE_VALUE_PARAMS` sweep, which reads session state
    directly — and both keys persist. Without the gate every later link would
    carry an orphan `cmp_layout=…&cmp_stimulus=…` that restores nothing, including
    links where `compare=` was deliberately withheld by the identity picker.
    """

    @staticmethod
    def _params(*, with_comparison: bool):
        at = AppTest.from_function(_orphan_compare_params_app)
        at.session_state["_with_comparison"] = with_comparison
        at.run()
        assert not at.exception, at.exception
        return at.session_state["_params"]

    def test_a_real_comparison_still_carries_both(self):
        """The control case: without this, the assertion below is vacuous."""
        params = self._params(with_comparison=True)
        assert params.get("compare") == ["p2:t2"]
        assert params.get("layout") == ["Stacked"]
        assert params.get("compare_stimulus") == ["B"]

    def test_no_comparison_means_no_compare_params(self):
        at = AppTest.from_function(_orphan_compare_params_app)
        at.run()
        assert not at.exception, at.exception
        params = at.session_state["_params"]
        assert "compare" not in params
        assert "layout" not in params
        assert "compare_stimulus" not in params
        # The rest of the settings half of the link is unaffected.
        assert params


def _secondary(name: str = "PoTeC", *, participant: str = "r1") -> SecondaryDataset:
    """A loaded comparison source, small enough to assert on."""
    words = _words(participant, "b0")
    fixations = _fixations(participant, "b0")
    return SecondaryDataset(
        name=name,
        words=words,
        fixations=fixations,
        combos=pd.DataFrame(
            {
                "participant_id": [participant],
                "trial_id": ["b0"],
                "text_id": ["t1"],
            }
        ),
        setup=SetupSnapshot(
            canvas_width=1680,
            canvas_height=1050,
            screen_provenance=Provenance.MEASURED,
        ),
    )


class TestBothPanelsNameTheirDataset:
    """A cross-dataset pair names A's corpus as well as B's.

    B's name comes free with the *Compare with* pick while A's source is
    implicit; a chip strip that labelled one panel with a corpus and the other
    with a bare reader id would read as though only B came from a dataset.
    """

    @staticmethod
    def _meta(*, source: SecondaryDataset | None, primary_dataset: str | None):
        return tabs._build_compare_meta(
            _words("p1", "t1"),
            _fixations("p1", "t1"),
            "p1",
            "t1",
            "r1" if source is not None else "p2",
            compare_trial="b0" if source is not None else "t2",
            source=source,
            primary_dataset=primary_dataset,
        )

    def test_cross_dataset_labels_carry_both_corpus_names(self):
        meta = self._meta(source=_secondary(), primary_dataset="OneStop")
        assert meta["label_primary"] == f"OneStop{tabs._COMPARE_DATASET_SEP}p1"
        assert meta["label_compare"] == f"PoTeC{tabs._COMPARE_DATASET_SEP}r1"

    def test_a_stays_bare_when_its_corpus_is_unknown(self):
        """No name to show beats an empty separator dangling off the label."""
        meta = self._meta(source=_secondary(), primary_dataset="")
        assert meta["label_primary"] == "p1"
        assert meta["label_compare"] == f"PoTeC{tabs._COMPARE_DATASET_SEP}r1"

    def test_same_dataset_names_neither(self):
        """The common case: one corpus printed twice tells the reader nothing."""
        words = pd.concat([_words("p1", "t1"), _words("p2", "t2")], ignore_index=True)
        fixations = pd.concat(
            [_fixations("p1", "t1"), _fixations("p2", "t2")], ignore_index=True
        )
        meta = tabs._build_compare_meta(
            words,
            fixations,
            "p1",
            "t1",
            "p2",
            compare_trial="t2",
            primary_dataset="OneStop",
        )
        assert meta["label_primary"] == "p1"
        assert meta["label_compare"] == "p2"


def test_a_second_dataset_without_words_still_names_its_text():
    """B's text id comes from its fixations when its dataset has no words table."""
    source = _secondary()
    meta = tabs._build_compare_meta(
        _words("p1", "t1"),
        _fixations("p1", "t1"),
        "p1",
        "t1",
        "r1",
        compare_trial="b0",
        source=replace(
            source,
            words=source.words.iloc[0:0],
            fixations=source.fixations.assign(text_id="passage 7"),
        ),
    )
    assert meta["text_id"] == "passage 7"


#: B's filters narrowed to a reader B does not have.
_NOBODY_IN_B = TrialFilters((Participants(("nobody",), ("cmpfilter_participants",)),))


class TestResolveCompareSource:
    """B's dataset resolves from state, before its one control line draws.

    The row has to know how many candidates B has to decide whether it carries a
    scrub slider, so the source and its ``cmp`` filters are read the way
    ``app.main`` reads A's: from session state, ahead of the widgets that write
    them (which render inside the row's own 🔎 popover).
    """

    def test_this_dataset_resolves_to_no_source(self, monkeypatch):
        import streamlit as st

        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY, THIS_DATASET

        st.session_state[COMPARE_SOURCE_KEY] = THIS_DATASET
        source, notice = tabs._resolve_compare_source({}, {})
        assert source is None
        assert notice == ""

    def test_an_unready_corpus_says_why_instead_of_falling_back(self):
        import streamlit as st

        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        st.session_state[COMPARE_SOURCE_KEY] = "PoTeC"
        source, notice = tabs._resolve_compare_source(
            {"PoTeC": False}, {"PoTeC": "Set its location first."}
        )
        assert source is None
        assert "Set its location first." in notice

    def test_stored_filters_narrow_the_pool_without_rendering_them(self, monkeypatch):
        import streamlit as st

        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        source = _secondary()
        monkeypatch.setattr(tabs, "load_secondary_dataset", lambda name: source)
        st.session_state[COMPARE_SOURCE_KEY] = "PoTeC"
        # Pretend the previous run already resolved this dataset, so the stored
        # filter result belongs to it.
        st.session_state[tabs._COMPARE_SOURCE_RESOLVED_KEY] = "PoTeC"
        st.session_state[f"{tabs._COMPARE_FILTER_PREFIX}_trial_filters"] = _NOBODY_IN_B
        full, notice = tabs._resolve_compare_source({"PoTeC": True}, {})
        assert full is source and notice == ""
        narrowed = tabs._compare_pool(full, "PoTeC")
        assert narrowed.fixations.empty, "B's own filters were not applied"

    def test_a_dataset_switch_ignores_the_previous_corpus_filters(self, monkeypatch):
        """Reader ids from the corpus you just left would empty the new pool."""
        import streamlit as st

        from scanpath_studio.ui.data_source import COMPARE_SOURCE_KEY

        source = _secondary()
        monkeypatch.setattr(tabs, "load_secondary_dataset", lambda name: source)
        st.session_state[COMPARE_SOURCE_KEY] = "PoTeC"
        st.session_state[tabs._COMPARE_SOURCE_RESOLVED_KEY] = "OneStop"
        st.session_state[f"{tabs._COMPARE_FILTER_PREFIX}_trial_filters"] = _NOBODY_IN_B
        narrowed = tabs._compare_pool(source, "PoTeC")
        assert narrowed is source, "the switch run should not narrow at all"
        assert st.session_state[tabs._COMPARE_SOURCE_RESOLVED_KEY] == "PoTeC"


def test_external_b_participant_filter_survives_reruns_and_can_be_cleared():
    from scanpath_studio.shared.session_keys import COMPARE_SOURCE_STATE_KEY
    from tests.conftest import APP_SCRIPT

    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.session_state["single_compare_toggle"] = True
    at.session_state[COMPARE_SOURCE_STATE_KEY] = "Bundled demo"
    at.run()
    picker = at.multiselect(key=editor_key(at, "cmpfilter_participants"))
    readers = list(picker.options)
    assert len(readers) == 4
    picker.select(readers[0]).run()
    for _ in range(3):
        assert not at.exception, at.exception
        picker = at.multiselect(key=editor_key(at, "cmpfilter_participants"))
        assert picker.options == readers
        assert picker.value == [readers[0]]
        trials = at.selectbox(key=editor_key(at, "single_compare_trial")).options
        assert trials and all(readers[0] in trial for trial in trials)
        at.run()
    at.multiselect(key=editor_key(at, "cmpfilter_participants")).unselect(
        readers[0]
    ).run()
    assert any(
        readers[1] in trial
        for trial in at.selectbox(key=editor_key(at, "single_compare_trial")).options
    )


@pytest.fixture(scope="module")
def _synthetic_vs_demo():
    """A = the synthetic trial, B = the paragraph screen of a Bundled demo
    reading with raw gaze, with the gaze-sample chip on and every other setting
    at its default."""
    import re

    from scanpath_studio.shared.session_keys import (
        COMPARE_SOURCE_STATE_KEY,
        SINGLE_COMPARE_SCREEN_ID,
    )
    from tests.conftest import APP_SCRIPT

    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.session_state["single_compare_toggle"] = True
    at.session_state[COMPARE_SOURCE_STATE_KEY] = "Bundled demo"
    at.session_state["trial_chip_fields"] = ["@gaze_sample_count"]
    at.run()
    at.session_state["single_compare_trial"] = "l37_273_2_2_2_Adv"
    at.session_state["single_compare_pos"] = "l37_273_2_2_2_Adv"
    at.session_state[SINGLE_COMPARE_SCREEN_ID] = "Paragraph"
    at.run()
    assert not at.exception, at.exception
    texts = [
        re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", el.value))
        for el in [*at.markdown, *at.caption, *at.warning]
    ]
    return texts


def test_the_uniform_colour_is_not_reported_missing(_synthetic_vs_demo):
    """The default colour is a rendering choice, not a field B lacks."""
    assert not [t for t in _synthetic_vs_demo if "isn't in both datasets" in t]


def test_a_cross_dataset_b_counts_its_own_gaze_samples(_synthetic_vs_demo):
    """B's samples are drawn, so B's chip counts them too."""
    table = next(t for t in _synthetic_vs_demo if "Number of gaze samples" in t)
    assert "18,583" in table, table


def test_b_qualified_for_compare_is_named_by_its_source_and_dataset():
    """B's namespaced copy is new every rerun: it is named, not hashed."""
    from scanpath_studio.dataio.data import (
        Assigned,
        frame_fingerprint,
        vouch_for_frames,
    )
    from scanpath_studio.dataio.readings import qualify_for_compare

    reading = pd.DataFrame({"participant_id": ["p1"] * 3, "trial_id": ["t1"] * 3})
    vouch_for_frames(reading)
    first = frame_fingerprint(qualify_for_compare(reading, "Corpus B"))
    assert isinstance(first, Assigned)
    assert frame_fingerprint(qualify_for_compare(reading, "Corpus B")) == first
    assert frame_fingerprint(qualify_for_compare(reading, "Corpus C")) != first


def test_share_code_loads_a_c_of_another_dataset_as_it_loads_b():
    """Share → Code's C of another dataset carries what a recipe loads it
    with, as B's does: its dataset's name, its stated screen and its tables'
    mapping, so both snippets look C up in that dataset's tables."""
    from scanpath_studio.figures import code_snippet as cs
    from scanpath_studio.figures.figure_mode import Mode
    from scanpath_studio.figures.view_request import ViewRequest

    words, fixations = _words("p1", "t1"), _fixations("p1", "t1")
    compare_meta = tabs._build_compare_meta(
        words, fixations, "p1", "t1", "p2", compare_trial="t1", compare_screen=None
    )
    extra = tabs._build_compare_meta(
        words,
        fixations,
        "p1",
        "t1",
        "r1",
        compare_trial="b0",
        compare_screen=None,
        source=_secondary(),
    )
    extra.update(letter="C", screen_id=None, samples_only=False)
    view = tabs._SnippetCompareView(
        screen_b=None,
        layout="side_by_side",
        stimulus="both",
        chart_comparison=False,
        raw_gaze_b=pd.DataFrame(),
        primary_raw_gaze=True,
        data_source=None,
    )
    compare = tabs._snippet_compare_target(compare_meta, [extra], {}, view)
    (c,) = compare.extras
    assert (c.ids, c.dataset, c.canvas) == (("r1", "b0"), "PoTeC", (1680, 1050))
    state = ViewRequest(
        mode=Mode.COMPARISON,
        settings={},
        participant="p1",
        trial="t1",
        compare=compare,
    )
    source = cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Bundled demo")
    code = cs.reproduction_code(source, state)
    assert "setup=setup_c" in code.python
    assert "dataset='PoTeC'" in code.python
    assert "--compare-canvas-c 1680x1050" in code.cli
    # The settings file states C's screen, as B's.
    selection: dict = {}
    tabs._publish_share_compared(selection, compare_meta, [extra], None)
    (entry,) = selection["compare_extras"]
    assert entry.entry()["canvas_px"] == {"width": 1680, "height": 1050}
