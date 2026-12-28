"""Compare mode's headless surface.

`compare_scanpaths` builds a two-scanpath figure from a script or a Makefile,
and the cross-dataset half of it is where the sharp edges are —
the participant-namespacing rule that `tests/test_compare_cross_dataset.py`
guards for the app has to hold here too, from a completely different caller.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
from scanpath_studio.figures import plots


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


def _measured(width: int = 1920, height: int = 1080) -> SetupSnapshot:
    return SetupSnapshot(
        canvas_width=width,
        canvas_height=height,
        screen_provenance=Provenance.MEASURED,
    )


def _pair():
    words = pd.concat(
        [_words("p1", "t1"), _words("p2", "t2", x0=400.0)], ignore_index=True
    )
    fixations = pd.concat(
        [_fixations("p1", "t1", y=70.0), _fixations("p2", "t2", y=300.0)],
        ignore_index=True,
    )
    return words, fixations


class TestSameDataset:
    @pytest.mark.parametrize("saccades", [False, True])
    def test_print_marks_distinguish_overlapping_readings_without_colour(
        self, saccades
    ):
        words, fixations = _pair()
        fixations["y"] = [70, 120, 70, 120, 70, 120]
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            palette="print",
            show_saccades=saccades,
            show_fixation_index=False,
            show_saccade_arrows=False,
            show_legend=False,
        )
        marks = [
            trace.marker
            for trace in fig.data
            if trace.type == "scatter"
            and trace.mode == "markers"
            and trace.hovertemplate
        ]
        assert (marks[0].color, marks[1].color) == ("#242424", "rgba(0,0,0,0)")
        assert marks[1].line.color == "#666666"
        lines = [trace.line.dash for trace in fig.data if trace.mode == "lines"]
        assert lines == (["solid", "dash"] if saccades else [])

    def test_overlay_builds(self):
        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words, fixations, ("p1", "t1"), ("p2", "t2"), canvas_size=(1920, 1080)
        )
        assert fig.data

    @pytest.mark.parametrize("layout", ["overlay", "side_by_side", "stacked"])
    def test_every_layout_builds(self, layout):
        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            layout=layout,
            canvas_size=(1920, 1080),
        )
        assert fig.data

    @pytest.mark.parametrize("layout", ["overlay", "side_by_side"])
    def test_a_trial_compared_with_itself_draws_each_side_once(self, layout):
        """The figure slices by (participant, trial), so two copies of one
        trial must be renamed apart or each side draws both copies. Same fixation
        count as p1-vs-p2 (three each) means one copy per side."""
        words, fixations = _pair()

        def points(trial_b):
            fig = api.compare_scanpaths(
                words,
                fixations,
                ("p1", "t1"),
                trial_b,
                layout=layout,
                canvas_size=(1920, 1080),
            )
            return sum(0 if t.x is None else len(t.x) for t in fig.data)

        assert points(("p1", "t1")) == points(("p2", "t2"))

    @pytest.mark.parametrize("layout", ["side_by_side", "stacked"])
    @pytest.mark.parametrize("show_legend", [True, False])
    def test_split_panels_are_always_titled_a_and_b(self, layout, show_legend):
        """Each panel says which scanpath it is, legend or not — and the top
        band is reserved for it, so the upper title is not clipped."""
        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            layout=layout,
            show_legend=show_legend,
            canvas_size=(1920, 1080),
        )
        titles = [a for a in fig.layout.annotations if a.name != "duration_size_key"]
        assert [t.text.split(" · ")[0] for t in titles] == ["A", "B"]
        assert fig.layout.margin.t > 0

    @pytest.mark.parametrize("layout", ["side_by_side", "stacked"])
    def test_the_legend_sits_between_the_title_and_the_panel_names(self, layout):
        """The legend has a row of its own in the split figure's top band,
        pinned in px above the panels' names. A paper fraction would rise with
        a tall (stacked, large-screen) figure, out of the band and under the
        title `annotate_figure` adds above it."""
        words, fixations = _pair()

        def build(title):
            return api.compare_scanpaths(
                words,
                fixations,
                ("p1", "t1"),
                ("p2", "t2"),
                layout=layout,
                labels=("Reader one", "Reader two"),
                canvas_size=(2560, 1440),
                title=title,
            )

        plain, titled = build(""), build("Some title")
        band = plain.layout.margin.t
        names_px = max(
            a.font.size or 16
            for a in plain.layout.annotations
            if a.text.startswith(("A · ", "B · "))
        )
        for fig in (plain, titled):
            layout_ = fig.layout
            plot_h = layout_.height - layout_.margin.t - layout_.margin.b
            legend_bottom = (layout_.legend.y - 1.0) * plot_h
            legend_top = legend_bottom + plots._default_legend_height(fig)
            assert legend_bottom >= names_px
            assert legend_top <= band + 1e-6
        # The title's band is added above the legend's, never over it.
        assert titled.layout.margin.t > band
        assert titled.layout.legend.y == pytest.approx(plain.layout.legend.y)

    @pytest.mark.parametrize("layout", ["side_by_side", "stacked"])
    @pytest.mark.parametrize(
        "legend_layout",
        [
            {"compare": {"position": "top-center-outside"}},
            {"size_key": {"position": "top-right-outside"}},
            {
                "compare": {"position": "top-left-outside"},
                "size_key": {"position": "top-center-outside"},
            },
        ],
        ids=["legend", "size-key", "both"],
    )
    def test_whatever_is_moved_above_the_panels_clears_their_names(
        self, layout, legend_layout
    ):
        """A legend or the size key moved to a spot above the panels stacks
        beyond their "A · …" / "B · …" names and the default legend, inside
        the top band the figure grows by."""
        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            layout=layout,
            labels=("Reader one", "Reader two"),
            canvas_size=(2560, 1440),
            show_duration_size_legend=True,
            legend_layout=legend_layout,
        )
        _plot_w, plot_h, margin = plots._plot_px(fig)
        floor = plots._panel_names_px(fig) + plots._default_legend_height(fig)
        assert plots._panel_names_px(fig) > 0
        bottoms = []
        if "compare" in legend_layout:
            moved = fig.layout.to_plotly_json()["legend2"]
            assert moved["yanchor"] == "bottom"
            bottoms.append((moved["y"] - 1.0) * plot_h)
        if "size_key" in legend_layout:
            labels = [
                a for a in fig.layout.annotations if a.name == "duration_size_key"
            ]
            assert labels
            bottoms += [a.yshift - a.font.size / 2 for a in labels]
        assert min(bottoms) >= floor
        assert max(bottoms) < margin["t"]

    def test_the_renamed_copy_never_reaches_a_label(self):
        """The rename is for slicing the figure; the legend names the real id."""
        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words, fixations, ("p1", "t1"), ("p1", "t1"), canvas_size=(1920, 1080)
        )
        names = {t.name for t in fig.data if t.name}
        assert names and not any("· B" in name for name in names), names

    @pytest.mark.parametrize(
        ("spelling", "layout"),
        [
            ("side-by-side", "side_by_side"),
            ("Side by side", "side_by_side"),
            (" STACKED ", "stacked"),
        ],
    )
    def test_a_layout_in_any_spelling_draws_that_layout(self, spelling, layout):
        """The API takes every spelling the app, a link and `--compare-layout` do."""
        words, fixations = _pair()

        def draw(name):
            return api.compare_scanpaths(
                words,
                fixations,
                ("p1", "t1"),
                ("p2", "t2"),
                layout=name,
                canvas_size=(1920, 1080),
            ).to_json()

        assert draw(spelling) == draw(layout)

    def test_an_unknown_layout_names_the_valid_ones(self):
        words, fixations = _pair()
        with pytest.raises(ValueError, match="overlay"):
            api.compare_scanpaths(
                words, fixations, ("p1", "t1"), ("p2", "t2"), layout="sideways"
            )

    def test_unknown_keyword_names_close_matches(self):
        words, fixations = _pair()
        with pytest.raises(TypeError, match="show_saccades"):
            api.compare_scanpaths(
                words, fixations, ("p1", "t1"), ("p2", "t2"), show_saccade=False
            )


class TestCrossDataset:
    """B arrives as its own pair of frames, its participant ids namespaced
    apart from A's — the app's cross-dataset rule, headless."""

    def test_colliding_ids_still_render_two_distinct_scanpaths(self):
        """Both corpora hold ``(p1, t1)``; un-namespaced, one reading draws twice."""
        fig = api.compare_scanpaths(
            _words("p1", "t1"),
            _fixations("p1", "t1", y=70.0),
            ("p1", "t1"),
            ("p1", "t1"),
            words_b=_words("p1", "t1"),
            fixations_b=_fixations("p1", "t1", y=300.0),
            dataset_b="PoTeC",
            layout="stacked",
            canvas_size=(1920, 1080),
        )
        per_trace = [
            {round(float(y)) for y in trace.y if y is not None}
            for trace in fig.data
            if getattr(trace, "y", None) is not None and len(trace.y)
        ]
        assert {70} in per_trace, per_trace
        assert {300} in per_trace, per_trace
        assert {70, 300} not in per_trace, "a panel drew both scanpaths"

    def test_overlay_on_one_screen_is_allowed(self):
        fig = api.compare_scanpaths(
            _words("p1", "t1"),
            _fixations("p1", "t1", y=70.0),
            ("p1", "t1"),
            ("p1", "t1"),
            words_b=_words("p1", "t1"),
            fixations_b=_fixations("p1", "t1", y=300.0),
            dataset_b="PoTeC",
            layout="overlay",
            setup=_measured(),
            setup_b=_measured(),
        )
        assert fig.data

    def test_overlay_on_two_screens_raises_rather_than_resolving(self):
        """Headless must NOT silently hand back a different layout.

        The app resolves an incomparable overlay to side-by-side, because a user
        can see what they got. A script cannot, so returning a differently-shaped
        figure than the one asked for is the wrong failure here.
        """
        with pytest.raises(
            ValueError, match="recorded on different screens"
        ) as excinfo:
            api.compare_scanpaths(
                _words("p1", "t1"),
                _fixations("p1", "t1"),
                ("p1", "t1"),
                ("p1", "t1"),
                words_b=_words("p1", "t1"),
                fixations_b=_fixations("p1", "t1", y=300.0),
                dataset_b="PoTeC",
                layout="overlay",
                setup=_measured(1920, 1080),
                setup_b=_measured(1680, 1050),
            )
        message = str(excinfo.value)
        assert "1680" in message
        # It says what this surface does — nothing was drawn — and how to ask
        # for the split here, not the app's "shown side by side instead".
        assert "side by side instead" not in message
        assert "layout='side_by_side'" in message
        # The surface-neutral reason rides along, so `render` can word the same
        # refusal in its own flags rather than echo Python syntax.
        reason = excinfo.value.reason
        assert "1680" in reason and reason in message
        assert "layout=" not in reason
        # Both screens were stated, so there is nothing to say about inferring.
        assert "read off" not in message

    def test_an_unstated_screen_names_the_parameter_that_states_it(self):
        """The reason says "recorded on different screens", but B's was
        only the extent of its data (400x300 here), so the refusal says so and
        names ``setup_b=``."""
        with pytest.raises(
            ValueError, match="recorded on different screens"
        ) as excinfo:
            api.compare_scanpaths(
                _words("p1", "t1"),
                _fixations("p1", "t1"),
                ("p1", "t1"),
                ("p1", "t1"),
                words_b=_words("p1", "t1"),
                fixations_b=_fixations("p1", "t1", y=300.0),
                dataset_b="PoTeC",
                canvas_size=(1920, 1080),
            )
        message = str(excinfo.value)
        assert "400×300" in message
        assert "B's screen was read off its data" in message
        assert "setup_b=" in message

    def test_a_split_layout_is_allowed_on_two_screens(self):
        fig = api.compare_scanpaths(
            _words("p1", "t1"),
            _fixations("p1", "t1"),
            ("p1", "t1"),
            ("p1", "t1"),
            words_b=_words("p1", "t1"),
            fixations_b=_fixations("p1", "t1", y=300.0),
            dataset_b="PoTeC",
            layout="side_by_side",
            setup=_measured(1920, 1080),
            setup_b=_measured(1680, 1050),
        )
        assert fig.data

    def test_disjoint_columns_do_not_break_the_merge(self):
        """Two corpora rarely ship the same measure set."""
        fig = api.compare_scanpaths(
            _words("p1", "t1"),
            _fixations("p1", "t1").assign(gpt2_surprisal=[1.0, 2.0, 3.0]),
            ("p1", "t1"),
            ("p1", "t1"),
            words_b=_words("p1", "t1"),
            fixations_b=_fixations("p1", "t1", y=300.0).assign(word_length=[3, 5, 3]),
            dataset_b="PoTeC",
            layout="stacked",
            canvas_size=(1920, 1080),
        )
        assert fig.data


class TestCompareStimulus:
    def test_b_only_drops_as_stimulus_layer(self):
        words, fixations = _pair()
        both = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            canvas_size=(1920, 1080),
            show_word_boxes=True,
        )
        only_b = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            canvas_size=(1920, 1080),
            compare_stimulus="b",
            show_word_boxes=True,
        )

        def lefts(fig):
            return {
                round(float(shape.x0))
                for shape in fig.layout.shapes
                if (shape.name or "").startswith("__sps_layer:word_boxes")
            }

        assert {100, 400} <= lefts(both)
        assert 100 not in lefts(only_b)
        assert 400 in lefts(only_b)


class TestFigureOptions:
    def test_comparison_kind_is_answerable(self):
        """`_reject_unknown_options` points callers at `figure_options()`.

        The error message says "api.figure_options() lists them with their
        defaults", so `figure_options("comparison")` must answer rather than
        raise.
        """
        options = api.figure_options("comparison")
        assert "compare_stimulus" not in options  # a named parameter, not a kwarg
        assert "show_word_boxes" in options
        assert "layout" not in options  # ditto
        # Animation-only settings are not comparison options.
        assert "playback_speed" not in options

    def test_unknown_kind_names_all_three(self):
        with pytest.raises(ValueError, match="comparison"):
            api.figure_options("nonsense")


class TestDualCoAnimationAcceptsCompareStimulus:
    def test_animate_scanpath_takes_compare_stimulus(self):
        """`_render_scanpath_animation` reads it, so the option set must allow it.

        Unlike `layout`/`style_a`/`canvas_b`, which the animation builder never
        reads, it is a reachable dual co-animation setting.
        """
        words, fixations = _pair()
        fig = api.animate_scanpath(
            words,
            fixations,
            "p1",
            "t1",
            canvas_size=(1920, 1080),
            words_b=_words("p2", "t2", x0=400.0),
            fixations_b=_fixations("p2", "t2", y=300.0),
            compare_stimulus="b",
        )
        assert fig.frames


class TestCoAnimationDrawsOneSecondReading:
    """`animate_scanpath` draws one reading of the B frames it is handed.

    `compare_scanpaths` takes B's *corpus* plus a `trial_b` pair, so frames
    passed the same way to the co-animation would otherwise draw every fixation
    in them. The selected reading uses only a subset. `trial_b` picks the
    reading, as it does there, and B frames holding several trials refuse
    rather than guess.
    """

    _A = ("l37_273", "l37_273_2_1_1_Ele")
    _B = ("l37_273", "l37_273_2_1_2_Ele")

    @staticmethod
    def _trace_b(fig):
        (trace,) = [trace for trace in fig.data if trace.name == "Scanpath B"]
        return trace

    def test_trial_b_picks_one_reading_out_of_the_corpus(self):
        from scanpath_studio.dataio.readings import extract_trial

        words, fixations = api.load_sample_data(names="canonical")
        reading_b = extract_trial(fixations, *self._B)
        # Each demo reading spans several screens; both sides draw the paragraph.
        expected = int((reading_b["screen_id"] == "Paragraph").sum())
        fig = api.animate_scanpath(
            words,
            fixations,
            *self._A,
            screen="Paragraph",
            trial_b=self._B,
            screen_b="Paragraph",
        )
        assert len(self._trace_b(fig).x) == expected

    def test_trial_b_is_looked_up_in_bs_own_frames(self):
        """A second dataset's reader is found in *its* frames, never in A's."""
        words, fixations = _pair()
        fig = api.animate_scanpath(
            words,
            fixations,
            "p1",
            "t1",
            canvas_size=(1920, 1080),
            words_b=pd.concat(
                [_words("p9", "t9"), _words("p8", "t8")], ignore_index=True
            ),
            fixations_b=pd.concat(
                [_fixations("p9", "t9", y=300.0), _fixations("p8", "t8", y=500.0)],
                ignore_index=True,
            ),
            trial_b=("p9", "t9"),
        )
        trace = self._trace_b(fig)
        assert len(trace.y) == 3
        # The replay's first frame holds each not-yet-reached fixation as None.
        assert {round(float(y)) for y in trace.y if y is not None} == {300}

    def test_an_in_place_edit_between_calls_still_finds_bs_reading(self):
        """B must be sliced fresh, as A is. Through `readings.extract_trial`'s
        position cache — keyed by the frame's identity, which an in-place edit
        keeps — a second call after the rows are reordered in place would
        return the same *positions*: as many rows, from somebody else's
        trials."""
        words, fixations = api.load_sample_data(names="canonical")
        fixations = fixations.copy()
        api._second_reading(words, fixations, None, None, self._B)
        reordered = fixations.sort_values(
            ["participant_id", "trial_id"], ascending=False
        )
        # Column by column, so `fixations` stays the same object.
        for column in fixations.columns:
            fixations[column] = reordered[column].to_numpy()
        _, fix_b, _ = api._second_reading(words, fixations, None, None, self._B)
        assert set(zip(fix_b["participant_id"], fix_b["trial_id"])) == {self._B}

    def test_b_frames_holding_several_trials_ask_for_trial_b(self):
        words, fixations = api.load_sample_data(names="canonical")
        with pytest.raises(ValueError, match=r"trial_b="):
            api.animate_scanpath(
                words, fixations, *self._A, words_b=words, fixations_b=fixations
            )

    def test_a_trial_b_that_is_not_there_is_refused_by_name(self):
        words, fixations = api.load_sample_data(names="canonical")
        with pytest.raises(ValueError, match="nobody"):
            api.animate_scanpath(
                words, fixations, *self._A, trial_b=("nobody", "nothing")
            )

    def test_one_trials_frames_still_need_no_trial_b(self):
        """The shape every existing caller passes — `render` slices B first."""
        words, fixations = _pair()
        fig = api.animate_scanpath(
            words,
            fixations,
            "p1",
            "t1",
            canvas_size=(1920, 1080),
            words_b=_words("p2", "t2", x0=400.0),
            fixations_b=_fixations("p2", "t2", y=300.0),
        )
        assert len(self._trace_b(fig).x) == 3


class TestCoAnimationAcrossTwoDatasets:
    """A co-animation draws both readings in A's coordinates — an overlay on
    one clock — so a reading from another dataset is held to the overlay's
    screen gate, in the API and in `render`, whether or not `--compare-canvas`
    states B's screen."""

    @staticmethod
    def _animate(**kwargs):
        return api.animate_scanpath(
            _words("p1", "t1"),
            _fixations("p1", "t1", y=70.0),
            "p1",
            "t1",
            words_b=_words("p9", "t9"),
            fixations_b=_fixations("p9", "t9", y=300.0),
            **kwargs,
        )

    @staticmethod
    def _points_b(fig) -> int:
        return len(TestCoAnimationDrawsOneSecondReading._trace_b(fig).x)

    def test_two_different_stated_screens_raise(self):
        from scanpath_studio.dataio.experimental_setup import IncomparableScreensError

        with pytest.raises(IncomparableScreensError) as excinfo:
            self._animate(
                dataset_b="PoTeC",
                setup=_measured(1920, 1080),
                setup_b=_measured(1680, 1050),
            )
        message = str(excinfo.value)
        assert "1680" in message
        assert "compare_scanpaths(layout='side_by_side')" in message
        # The surface-neutral reason rides along, for `render` to reword.
        assert excinfo.value.reason in message
        assert "layout=" not in excinfo.value.reason

    def test_a_screen_nobody_stated_is_read_off_the_data(self):
        """B's screen is inferred, as the static overlay infers it (400x300 for
        these frames), never assumed to be A's."""
        from scanpath_studio.dataio.experimental_setup import IncomparableScreensError

        with pytest.raises(IncomparableScreensError, match="400×300") as excinfo:
            self._animate(dataset_b="PoTeC", canvas_size=(1920, 1080))
        # …and the refusal says the screen was inferred, and how to state it.
        message = str(excinfo.value)
        assert "B's screen was read off its data" in message
        assert "setup_b=" in message

    def test_dataset_b_names_bs_readers(self):
        """`dataset_b` prefixes B's participant ids, as `compare_scanpaths` and
        the app's co-animation do, so a hover says whose reader it is."""
        fig = self._animate(
            dataset_b="PoTeC",
            setup=_measured(),
            setup_b=_measured(),
            fixation_hover_fields=("participant_id",),
        )
        trace = TestCoAnimationDrawsOneSecondReading._trace_b(fig)
        assert {row[0] for row in trace.customdata} == {"PoTeC · p9"}

    def test_setup_b_alone_declares_a_second_dataset(self):
        from scanpath_studio.dataio.experimental_setup import IncomparableScreensError

        with pytest.raises(IncomparableScreensError):
            self._animate(setup=_measured(1920, 1080), setup_b=_measured(1680, 1050))

    def test_one_screen_draws_the_co_animation(self):
        fig = self._animate(dataset_b="PoTeC", setup=_measured(), setup_b=_measured())
        assert self._points_b(fig) == 3

    def test_a_match_on_an_unrecorded_screen_draws_with_a_warning(self, caplog):
        assumed = SetupSnapshot(
            canvas_width=1920,
            canvas_height=1080,
            screen_provenance=Provenance.ASSUMED,
        )
        with caplog.at_level("WARNING", logger="scanpath_studio.api"):
            fig = self._animate(dataset_b="PoTeC", setup=_measured(), setup_b=assumed)
        assert self._points_b(fig) == 3
        assert any("animate_scanpath" in r.getMessage() for r in caplog.records)

    def test_b_frames_without_either_are_not_checked(self):
        """How `render --compare-participant … --compare-trial …` alone passes a reading of A's own
        dataset: two readings of one corpus can span different extents, so
        inferring a canvas from each would refuse pairs that shared a screen."""
        fig = self._animate(canvas_size=(1920, 1080))
        assert self._points_b(fig) == 3

    def test_dataset_b_without_bs_frames_is_an_error(self):
        words, fixations = _pair()
        with pytest.raises(ValueError, match="words_b"):
            api.animate_scanpath(
                words, fixations, "p1", "t1", trial_b=("p2", "t2"), dataset_b="PoTeC"
            )

    def test_setup_draws_the_replay_on_as_screen(self):
        """`setup` covers A's canvas as it does in `compare_scanpaths`, so the
        replay is drawn on the screen the gate compared."""
        fig = api.animate_scanpath(
            _words("p1", "t1"),
            _fixations("p1", "t1"),
            "p1",
            "t1",
            setup=_measured(1234, 777),
        )
        assert tuple(fig.layout.xaxis.range) == (0, 1234)
        assert tuple(fig.layout.yaxis.range) == (777, 0)


@pytest.mark.parametrize("layout", ["overlay", "side_by_side", "stacked"])
def test_the_default_comparison_draws_the_apps_marker_opacity(monkeypatch, layout):
    """The app seeds each scanpath's `cmp{idx}_fixation_opacity` from the same constant
    the builder falls back to, so the app's and a headless caller's default
    figures agree."""
    from scanpath_studio.ui import controls

    seeded: dict = {}
    monkeypatch.setattr(
        controls, "seed_default", lambda key, default: seeded.setdefault(key, default)
    )
    controls._seed_compare_styles()

    words = pd.concat([_words("p1", "t1"), _words("p2", "t1")], ignore_index=True)
    fixations = pd.concat(
        [_fixations("p1", "t1"), _fixations("p2", "t1")], ignore_index=True
    )
    fig = api.compare_scanpaths(
        words, fixations, ("p1", "t1"), ("p2", "t1"), layout=layout
    )
    # The heatmap colour bar's carrier trace (no points) is not a scanpath.
    opacities = [
        t.marker.opacity
        for t in fig.data
        if t.mode and "markers" in t.mode and t.name != "comparison heatmap colorbar"
    ]
    assert opacities == [
        seeded["cmp0_fixation_opacity"],
        seeded["cmp1_fixation_opacity"],
    ]


class TestBoxOutline:
    """Each reading's word boxes are outlined in its fixation colour unless its
    style names a `word_box_color` — the *Line* row of the Compare rail's per-scanpath
    word-box groups."""

    @staticmethod
    def _outlines(**styles) -> set:
        from scanpath_studio.figures.plots import _shape_layer

        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            layout="side_by_side",
            canvas_size=(1920, 1080),
            show_word_boxes=True,
            **styles,
        )
        return {
            shape.line.color
            for shape in fig.layout.shapes
            if _shape_layer(shape) == "word_boxes"
        }

    def test_the_default_is_each_scanpaths_colour(self):
        outlines = self._outlines(
            style_a={"fixation_color": "#aa0000"}, style_b={"fixation_color": "#0000aa"}
        )
        assert outlines == {"#aa0000", "#0000aa"}

    def test_a_box_color_overrides_it_per_scanpath(self):
        outlines = self._outlines(
            style_a={"fixation_color": "#aa0000", "word_box_color": "#123456"},
            style_b={"fixation_color": "#0000aa"},
        )
        assert outlines == {"#123456", "#0000aa"}


class TestBoxFill:
    """Each reading's word boxes are filled with the figure's fill colour unless
    its style names a `word_box_fill_color` — the Compare rail's per-scanpath *Fill*."""

    @staticmethod
    def _fills(**kwargs) -> set:
        from scanpath_studio.figures.plots import _shape_layer

        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            layout="side_by_side",
            canvas_size=(1920, 1080),
            show_word_boxes=True,
            word_box_fill_opacity=0.3,
            **kwargs,
        )
        return {
            shape.fillcolor
            for shape in fig.layout.shapes
            if _shape_layer(shape) == "word_boxes"
        }

    def test_the_default_is_the_figures_fill(self):
        assert len(self._fills(word_box_fill_color="#00aa00")) == 1

    def test_a_box_fill_color_overrides_it_per_scanpath(self):
        same = self._fills(word_box_fill_color="#00aa00")
        split = self._fills(
            word_box_fill_color="#00aa00", style_b={"word_box_fill_color": "#aa00aa"}
        )
        assert len(split) == 2 and same < split


class TestBoxOpacity:
    """Each reading's word boxes are drawn at the figure's outline and fill
    opacities unless its style names its own — the Compare rail's per-scanpath
    *Line* / *Fill* opacity. 0 is kept: it hides that reading's outline or fill."""

    @staticmethod
    def _boxes(**kwargs) -> dict:
        from scanpath_studio.figures.plots import _shape_layer

        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            layout="side_by_side",
            canvas_size=(1920, 1080),
            show_word_boxes=True,
            word_box_color="#000000",
            word_box_fill_color="#00aa00",
            word_box_line_opacity=0.5,
            word_box_fill_opacity=0.3,
            style_a={"word_box_color": "#000000"},
            **kwargs,
        )
        panels: dict = {}
        for shape in fig.layout.shapes:
            if _shape_layer(shape) == "word_boxes":
                panels.setdefault(shape.xref, set()).add(
                    (shape.line.color, shape.fillcolor)
                )
        return panels

    def test_the_default_is_the_figures(self):
        a, b = self._boxes().values()
        assert {fill for _line, fill in a} == {fill for _line, fill in b}

    def test_a_style_sets_one_readings_own(self):
        panels = self._boxes(
            style_b={
                "word_box_color": "#000000",
                "word_box_line_opacity": 0.9,
                "word_box_fill_opacity": 0,
            }
        )
        ((a_line, a_fill),) = panels["x"]
        ((b_line, b_fill),) = panels["x2"]
        assert a_fill.endswith("0.3)") and b_fill.endswith("0)")
        assert a_line.endswith("0.5)") and b_line.endswith("0.9)")


class TestRawGazeColor:
    """Each reading's raw-gaze samples take its fixation colour unless its style
    names a `raw_gaze_color` — the Compare rail's per-scanpath raw-gaze *Color*."""

    @staticmethod
    def _colors(**styles) -> set:
        words, fixations = _pair()
        raw = pd.concat(
            [
                pd.DataFrame(
                    {
                        "participant_id": p,
                        "trial_id": t,
                        "x": [100.0, 110.0],
                        "y": [100.0, 105.0],
                        "timestamp_ms": [0.0, 2.0],
                    }
                )
                for p, t in (("p1", "t1"), ("p2", "t2"))
            ],
            ignore_index=True,
        )
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            layout="side_by_side",
            canvas_size=(1920, 1080),
            raw_gaze=raw,
            show_raw_gaze=True,
            **styles,
        )
        return {t.marker.color for t in fig.data if "raw gaze" in (t.name or "")}

    def test_the_default_is_each_scanpaths_colour(self):
        colors = self._colors(
            style_a={"fixation_color": "#aa0000"}, style_b={"fixation_color": "#0000aa"}
        )
        assert colors == {"#aa0000", "#0000aa"}

    def test_a_raw_gaze_color_overrides_it_per_scanpath(self):
        colors = self._colors(
            style_a={"fixation_color": "#aa0000"},
            style_b={"fixation_color": "#0000aa", "raw_gaze_color": "#00aa00"},
        )
        assert colors == {"#aa0000", "#00aa00"}


class TestHeatmapColorscale:
    """Each reading's word-box heatmap takes the figure's colour scale unless its
    style names a `heatmap_colorscale` — then each gets its own colour bar, on
    the one shared range."""

    @staticmethod
    def _bars(layout: str, **styles) -> list:
        words, fixations = _pair()
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t2"),
            layout=layout,
            canvas_size=(1920, 1080),
            show_heatmap=True,
            heatmap_colorscale="Reds",
            **styles,
        )
        return [
            t.marker
            for t in fig.data
            if t.name == "comparison heatmap colorbar" and t.marker.showscale
        ]

    @pytest.mark.parametrize("layout", ["overlay", "side_by_side"])
    def test_one_bar_while_the_scales_agree(self, layout):
        bars = self._bars(layout)
        assert len(bars) == 1

    @pytest.mark.parametrize("layout", ["overlay", "side_by_side"])
    def test_a_bar_each_on_one_range_when_they_differ(self, layout):
        bars = self._bars(layout, style_b={"heatmap_colorscale": "Blues"})
        assert len(bars) == 2
        assert bars[0].colorscale != bars[1].colorscale
        assert (bars[0].cmin, bars[0].cmax) == (bars[1].cmin, bars[1].cmax)


class TestReadingChartOverlay:
    """On reading-chart axes an overlay draws both readings in one panel, and
    Saccades joins each reading's fixations in reading order."""

    @staticmethod
    def _compare(fields=("word_id", "order_in_trial"), **kwargs):
        fix_b = _fixations("p9", "t9", y=300.0).assign(word_id=[0, 2, 1])
        return api.compare_scanpaths(
            _words("p1", "t1"),
            _fixations("p1", "t1"),
            ("p1", "t1"),
            ("p9", "t9"),
            words_b=_words("p9", "t9"),
            fixations_b=fix_b,
            dataset_b="PoTeC",
            x_field=fields[0],
            y_field=fields[1],
            labels=("First", "Second"),
            **kwargs,
        )

    def test_an_overlay_puts_both_readings_on_one_pair_of_axes(self):
        fig = self._compare(layout="overlay")
        assert {t.xaxis for t in fig.data} == {"x"}
        assert "xaxis2" not in fig.layout
        named = {t.name for t in fig.data if t.mode == "markers"}
        assert {"First", "Second"} <= named
        assert [a.text for a in fig.layout.annotations if "<br>B · " in str(a.text)]

    @pytest.mark.parametrize("layout", ["overlay", "side_by_side"])
    def test_saccades_join_each_reading_in_fixation_order(self, layout):
        fig = self._compare(layout=layout)
        lines = [t for t in fig.data if t.name == "Fixation sequence"]
        assert [list(t.x) for t in lines] == [[0, 1, 2], [0, 2, 1]]
        assert [list(t.y) for t in lines] == [[1, 2, 3], [1, 2, 3]]
        quiet = self._compare(layout=layout, show_saccades=False)
        assert not [t for t in quiet.data if t.name == "Fixation sequence"]

    def test_only_a_screen_position_axis_needs_one_screen_size(self):
        from scanpath_studio.dataio.experimental_setup import IncomparableScreensError

        screens = dict(setup=_measured(1920, 1080), setup_b=_measured(1680, 1050))
        fig = self._compare(layout="overlay", **screens)
        assert {t.xaxis for t in fig.data} == {"x"}
        with pytest.raises(IncomparableScreensError):
            self._compare(("order_in_trial", "x"), layout="overlay", **screens)


def test_the_sequence_line_joins_the_fixations_either_side_of_an_unplaced_one():
    """A fixation off every word has no word id: the line skips it rather than
    breaking there."""
    fixations = _fixations("p1", "t1").assign(word_id=[0.0, float("nan"), 2.0])
    fig = api.plot_scanpath(
        _words("p1", "t1"),
        fixations,
        "p1",
        "t1",
        x_field="word_id",
        y_field="order_in_trial",
    )
    (line,) = [t for t in fig.data if t.name == "Fixation sequence"]
    assert (list(line.x), list(line.y)) == ([0, 2], [1, 3])


def test_a_word_axis_overlay_of_two_texts_says_what_it_lines_up():
    from scanpath_studio.ui.tabs import _different_texts_note

    note = _different_texts_note("t1", "t2", word_axis=True)
    assert "word *n* of one text sits on word *n* of the other" in note
    assert _different_texts_note("t1", "t1", word_axis=True) is None
