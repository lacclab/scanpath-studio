"""Check the exact frames that HTML replays draw on demand, including after a seek."""

from __future__ import annotations

import copy
import functools
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from plotly.io.json import to_json_plotly

from scanpath_studio import api
from scanpath_studio.dataio import data
from scanpath_studio.figures import plots
from scanpath_studio.figures.plots import (
    _CONTROLS_SAFETY_PX,
    CONTROLS_MARGIN_PX,
    REPLAY_TOOLBAR_PX,
    _packed_frames_script,
    animation_player_post_script,
    pack_replay_frames,
    replay_page,
    replay_page_box,
)
from scanpath_studio.ui import tabs

NODE = shutil.which("node")
HARNESS = Path(__file__).parent / "fixtures" / "replay_frames_harness.js"
needs_node = pytest.mark.skipif(
    NODE is None, reason="needs node to run the replay page's JavaScript"
)

# The longest recorded paragraph reading in the bundled demo.
LONGEST = ("l7_183", "l7_183_2_1_5_Adv")


@functools.cache
def _demo():
    """The demo's paragraph screens as single-screen tables, on the demo's
    recorded screen: each replay plays a whole paragraph, its fixations
    numbered from the paragraph's first, as `fixation_index_range` below counts."""
    recorded = api.load_sample_data(names="canonical")[0].attrs
    words, fixations = api.load_scanpath_data(
        *(
            table[table["part"] == "Paragraph"].drop(columns=["part", "screen_index"])
            for table in data.read_sample_tables()
        ),
        names="canonical",
    )
    for frame in (words, fixations):
        frame.attrs.update(recorded)
    return words, fixations


@functools.cache
def _replay(kind: str):
    words, fixations = _demo()
    pid, tid = LONGEST
    if kind == "longest":
        return api.animate_scanpath(
            words, fixations, pid, tid, anim_grid_step_ms=50, anim_max_frames=360
        )
    if kind == "single":
        # Every layer the single replay animates: the trail (coloured by a
        # metric), index labels, saccades + arrowheads, the current-fixation ring
        # and a Highlight flag overlay — on a Fine grid.
        return api.animate_scanpath(
            words,
            fixations,
            pid,
            tid,
            fixation_index_range=(1, 40),
            show_fixation_index=True,
            show_saccade_arrows=True,
            color_by="duration_ms",
            fixation_flags={"short": {"mode": "Highlight", "threshold_ms": 150}},
            anim_grid_step_ms=40,
            anim_max_frames=900,
        )
    # The Animate + Compare co-animation: two trails on one clock.
    other = api.list_trials(words, fixations)
    pid_b, tid_b = other[other.participant_id != pid].iloc[0]
    return api.animate_scanpath(
        words,
        fixations,
        pid,
        tid,
        fixation_index_range=(1, 30),
        trial_b=(pid_b, tid_b),
        fixation_index_range_b=(1, 30),
        show_saccade_arrows=True,
    )


def _decode(script: str, tmp_path, count, layout=None) -> dict:
    path = tmp_path / "config.json"
    path.write_text(
        to_json_plotly({"script": script, "layout": layout, "count": count}),
        encoding="utf-8",
    )
    done = subprocess.run(
        [NODE, str(HARNESS), str(path)],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return json.loads(done.stdout)


def _same(a, b) -> bool:
    """JSON-value equality as JavaScript sees it: ``1 == 1.0``, ``True != 1``."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return type(a) is type(b) and a == b


def _as_written(frames) -> list:
    """The frames as `to_html` wrote them into the page, read back."""
    return json.loads(to_json_plotly(frames))


def test_replay_with_fixations_hidden():
    from scanpath_studio.dataio.synthetic import load_synthetic_data

    words, fixations = load_synthetic_data()
    pid, tid = fixations.iloc[0][["participant_id", "trial_id"]]
    fig = api.animate_scanpath(
        words,
        fixations,
        pid,
        tid,
        show_fixations=False,
        show_saccade_arrows=True,
        show_fixation_index=True,
        show_text=False,
        color_by="line",
        fixation_symbol="heart",
        show_duration_size_legend=True,
        fixation_flags={"short": {"mode": "Highlight", "threshold_ms": 110}},
        anim_grid_step_ms=100,
    )
    assert [t.name for t in fig.data] == ["saccades", "saccade direction"]
    times = fig.layout.meta["scanpath_frame_times_ms"]
    assert len(times) == len(fig.frames) > 1
    assert times[-1] == fixations.timestamp_ms.iloc[-1] + fixations.duration_ms.iloc[-1]
    for time_ms, frame in zip(times, fig.frames, strict=True):
        lines, arrows = frame.data
        reached = fixations[fixations.timestamp_ms <= time_ms]
        segments = list(zip(reached.x, reached.x.iloc[1:]))
        assert [x for x in lines.x if x is not None] == [
            x for segment in segments for x in segment
        ]
        assert sum(x is not None for x in arrows.x) == len(segments)


class TestTheBrowserGetsTheSameFrames:
    @needs_node
    @pytest.mark.parametrize("dual", [False, True])
    @pytest.mark.parametrize("show_fixations", [True, False])
    @pytest.mark.parametrize("grow_and_fade", [False, True])
    @pytest.mark.parametrize("history", ["current", "trail", "all"])
    def test_compact_streamlit_frames_match_every_full_trace(
        self, dual, show_fixations, grow_and_fade, history, tmp_path
    ):
        from scanpath_studio.dataio.synthetic import load_synthetic_data
        from scanpath_studio.figures import plots, replay_frames

        words, fixations = load_synthetic_data()
        other = fixations.iloc[:4].assign(
            timestamp_ms=[0, 51, 123, 287], duration_ms=[20, 30, 25, 37]
        )
        kwargs = dict(
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            autoplay=False,
            fixations_b=other if dual else None,
            words_b=words if dual else None,
            show_raw_gaze=True,
            raw_gaze=fixations.iloc[:3].assign(timestamp_ms=[-40, 25, 100]),
            raw_gaze_b=other if dual else None,
            gaze_history=history,
            gaze_fade=grow_and_fade,
            gaze_hold=grow_and_fade,
            gaze_trail_ms=100,
            show_fixations=show_fixations,
            show_fixation_index=True,
            show_saccade_arrows=True,
            # A glyph neither grows nor fades, so those draw plain markers.
            fixation_symbol="circle" if grow_and_fade else "heart",
            fixation_outline_color="magenta",
            fixation_flags={"short": {"mode": "Highlight", "threshold_ms": 110}},
            anim_grid_step_ms=70,
            grow_fixations=grow_and_fade,
            fade_fixations=grow_and_fade,
            highlight_current_word=grow_and_fade,
            trail_fixations=grow_and_fade,
            trail_length=1,
            gaze_spotlight=grow_and_fade,
        )
        full, _ = plots.build_scanpath_replay(words, fixations, **kwargs)
        compact, _ = plots.build_scanpath_replay(
            words, fixations, compact=True, **kwargs
        )
        assert len(compact.frames) == 1 < len(full.frames)
        page, script = plots.replay_page(compact)
        assert "frames" not in page
        expected = _as_written(full.to_dict()["frames"])
        assert _same(
            _decode(script, tmp_path, len(expected), page["layout"])["frames"], expected
        )
        assert _same(
            _as_written(replay_frames.expand_figure(compact.to_dict())["frames"]),
            expected,
        )

    @needs_node
    @pytest.mark.parametrize("sampled", ["neither", "first", "both"])
    @pytest.mark.parametrize("hold", [False, True])
    def test_a_spotlight_follows_whatever_each_reading_plays(
        self, sampled, hold, tmp_path
    ):
        from scanpath_studio.dataio.synthetic import load_synthetic_data
        from scanpath_studio.figures import plots, replay_frames

        words, fixations = load_synthetic_data()
        fixations = fixations.astype({"x": float, "y": float})
        # Close enough for the two circles to overlap, and one without a place.
        other = fixations.assign(x=fixations["x"] + 30, y=fixations["y"] + 11)
        fixations.loc[fixations.index[2], "x"] = float("nan")
        samples = fixations.assign(timestamp_ms=range(0, 60 * len(fixations), 60))
        kwargs = dict(
            canvas_width=800,
            canvas_height=600,
            base_font_size=16,
            autoplay=False,
            fixations_b=other,
            words_b=words,
            show_raw_gaze=sampled != "neither",
            raw_gaze=None if sampled == "neither" else samples,
            raw_gaze_b=samples if sampled == "both" else None,
            gaze_hold=hold,
            anim_grid_step_ms=70,
            gaze_spotlight=True,
        )
        full, _ = plots.build_scanpath_replay(words, fixations, **kwargs)
        compact, _ = plots.build_scanpath_replay(
            words, fixations, compact=True, **kwargs
        )
        page, script = plots.replay_page(compact)
        expected = _as_written(full.to_dict()["frames"])
        decoded = _decode(script, tmp_path, len(expected), page["layout"])["frames"]
        assert _same(decoded, expected)
        assert _same(
            _as_written(replay_frames.expand_figure(compact.to_dict())["frames"]),
            expected,
        )

    @needs_node
    def test_native_frame_template_keeps_full_fixation_opacity_on_a_sample_step(self):
        from scanpath_studio.dataio.synthetic import load_synthetic_data
        from scanpath_studio.figures import replay_frames

        words, fixes = load_synthetic_data()
        fig = api.animate_scanpath(
            words,
            fixes,
            raw_gaze=fixes.assign(timestamp_ms=range(len(fixes))),
            compact=False,
            fade_fixations=True,
        )
        template = fig.frames[-1].to_plotly_json()
        runs = fig.layout.meta[replay_frames.READINGS]
        first = runs[0]["times"][0]
        js = (
            replay_frames.FRAME_AT_JS
            + """
            const [terminal, readings, t] = JSON.parse(require('fs').readFileSync(0));
            console.log(JSON.stringify(frameAtTime(terminal, readings, t, 'step')));
        """
        )
        result = subprocess.run(
            [NODE, "-e", js],
            text=True,
            input=to_json_plotly([template, runs, first]),
            capture_output=True,
            check=True,
        )
        opacities = json.loads(result.stdout)["data"][runs[0]["trails"][0]]["marker"][
            "opacity"
        ]
        assert opacities == [
            template["data"][runs[0]["trails"][0]]["marker"]["opacity"][-1]
        ] * len(fixes)

    @needs_node
    @pytest.mark.parametrize("kind", ["single", "dual"])
    def test_decoded_frames_equal_the_frames_the_page_used_to_carry(
        self, kind, tmp_path
    ):
        fig = _replay(kind)
        _page, script = replay_page(fig)
        decoded = _decode(script, tmp_path, len(fig.frames))
        expected = _as_written(fig.to_dict()["frames"])
        assert decoded["calls"] == 0
        assert len(decoded["frames"]) == len(expected) > 50
        assert _same(decoded["frames"], expected)

    @needs_node
    def test_every_kind_of_change_survives_the_round_trip(self, tmp_path):
        # The generic cases the replay builder happens not to produce —
        # a key that appears or goes, a type that changes, a bool that must not
        # become 1, a patched and a resized array, an ndarray, a frame without
        # `traces`, a frame-level key, unicode and markup in strings.
        frames = [
            {
                "name": "0",
                "traces": [3, 5],
                "data": [
                    {"x": [1, None, None], "marker": {"size": 4, "line": {"w": 1}}},
                    {"text": ["a", "b"], "visible": True},
                ],
            },
            {
                "name": "1",
                "traces": [3, 5],
                "data": [
                    {"x": [1, 2, None], "marker": {"size": 4}},
                    {"text": ["a", "</script>"], "visible": 1},
                ],
            },
            {
                "name": "2",
                "traces": [5, 3],
                "data": [
                    {"text": None, "extra": {"k": [1.5]}},
                    {"x": [1, 2, 3, 4], "marker": {"size": [4, 5]}},
                ],
            },
            {
                "name": "3",
                "group": "g",
                "data": [
                    {"customdata": np.array([[1, 2.5], [3, 4.0]])},
                    {"text": ["{plot_id}", "ü → 😀"]},
                ],
            },
            {
                "name": "4",
                "data": [
                    {"customdata": np.array([[1, 2.5], [3, 9.0]])},
                    {"text": ["{plot_id}", "ü → 😀"]},
                ],
            },
            {"name": "5"},
        ]
        decoded = _decode(_packed_frames_script(frames), tmp_path, len(frames))
        assert _same(decoded["frames"], _as_written(frames))


class TestValuesTheEncoderMustNotMisjudge:
    """Values whose `==` raises or lies must still be carried."""

    def test_pd_na_against_none_is_carried_not_raised(self):
        # A nullable (`Int64`) fixation column reaches a frame as `pd.NA`, where
        # the frame before held `None`; `None != pd.NA` raises TypeError.
        frames = [
            {"data": [{"x": [1, None]}]},
            {"data": [{"x": [1, pd.NA]}]},
            {"data": [{"x": pd.NA}]},
            {"data": [{"x": None}]},
        ]
        packed = pack_replay_frames(frames)
        assert packed[1]["p"][0] is not None
        assert packed[2]["p"][0] is not None
        assert packed[3]["p"][0] is not None

    def test_a_zero_that_changes_sign_is_carried(self):
        frames = [
            {"data": [{"x": [0.0, 1.0], "y": 0.0}]},
            {"data": [{"x": [-0.0, 1.0], "y": -0.0}]},
            {"data": [{"x": [-0.0, 1.0], "y": -0.0}]},
        ]
        packed = pack_replay_frames(frames)
        changed = packed[1]["p"][0][1]
        assert math.copysign(1.0, changed["y"][1]) == -1.0
        assert math.copysign(1.0, changed["x"][1][0]) == -1.0
        assert packed[2]["p"][0] is None

    def test_a_null_data_key_is_kept(self):
        packed = pack_replay_frames([{"name": "0", "data": None}])
        assert packed == [{"name": "0", "data": None}]

    def test_the_value_comparison_follows_json_not_python_equality(self):
        class _RaisingEq:
            def __eq__(self, other: object) -> bool:
                raise ValueError

        cases = [
            # Scalars: the type decides first, then `==`, then a zero's sign.
            (1, 1.0, False),
            (True, 1, False),
            ("a", "a", True),
            ("a", "b", False),
            (None, None, True),
            (1.5, 1.5, True),
            (0.0, 0.0, True),
            (0.0, -0.0, False),
            (pd.NA, pd.NA, False),
            (_RaisingEq(), _RaisingEq(), False),
            # Arrays: dtype, shape, then bytes, or elements for an object array.
            (np.array([1, 2]), np.array([1, 2]), True),
            (np.array([1, 2]), np.array([1.0, 2.0]), False),
            (np.array([1, 2]), np.array([[1, 2]]), False),
            (np.array([0.0]), np.array([-0.0]), False),
            (np.array([1, "a"], dtype=object), np.array([1, "a"], dtype=object), True),
            (np.array([1, "a"], dtype=object), np.array([1, "b"], dtype=object), False),
            # Mappings: the same keys, each value the same.
            ({"a": 1, "b": [2]}, {"a": 1, "b": [2]}, True),
            ({"a": 1}, {"b": 1}, False),
            ({"a": 0.0}, {"a": -0.0}, False),
            # Sequences: length, `==`, each element's type, nesting, zero signs.
            ([1, 2], [1, 2, 3], False),
            ([1, 2], [1, 3], False),
            ((1, "a"), (1, "a"), True),
            ([1, 2.0], [1.0, 2], False),
            ([None], [pd.NA], False),
            ([1], [pd.NA], False),
            ([np.array([1, 2])], [np.array([1, 2])], True),
            ([np.array([1, 2])], [np.array([1, 3])], False),
            ([[1], (2,), {"k": 3}], [[1], (2,), {"k": 3}], True),
            ([{"a": 0.0}], [{"a": -0.0}], False),
            ([0.0, 1.0], [0.0, 1.0], True),
            ([0.0, 1.0], [-0.0, 1.0], False),
            ([1.5, 2.5], [1.5, 2.5], True),
        ]
        for a, b, same in cases:
            assert plots._same_value(a, b) is same, (a, b)

    @pytest.mark.parametrize(
        "custom", [{"traces": {"dtype": "i1", "bdata": "AQI="}}, {"baseframe": "0"}]
    )
    def test_frames_requiring_plotly_resolution_keep_named_frames(self, custom):
        fig_dict = _replay("single").to_dict()
        fig_dict["frames"][1].update(custom)
        figure, script = replay_page(fig_dict)
        assert figure["frames"] is fig_dict["frames"]
        assert script == animation_player_post_script(fig_dict)


class TestThePageIsSmall:
    def test_the_longest_demo_trial_is_a_small_page(self):
        # Exercise the full 360-frame budget on a real reading. Repeating each
        # frame's unchanged traces would push the page well above this limit.
        fig = _replay("longest")
        assert len(fig.frames) == 360
        markup = tabs._true_scale_plot_html(fig, key="k", figure_dict=fig.to_dict())
        assert len(markup.encode()) < 500_000
        assert "Plotly.addFrames('" not in markup  # plotly.py's own, unpacked

    def test_a_frame_that_changes_nothing_costs_next_to_nothing(self):
        fig = _replay("single")
        frames = fig.to_dict()["frames"]
        packed = pack_replay_frames(frames)
        later = len(to_json_plotly(packed[1:])) / (len(packed) - 1)
        first = len(to_json_plotly(packed[:1]))
        assert later < first / 20


class TestTheFigureIsUntouched:
    def test_the_figure_dict_keeps_its_frames(self):
        # The cached view hands the same dict to the GIF/MP4 export afterwards.
        fig = _replay("single")
        figure_dict = fig.to_dict()
        before = copy.deepcopy(figure_dict)
        page, script = replay_page(figure_dict)
        assert "frames" not in page
        assert figure_dict["frames"] and _same(
            _as_written(figure_dict), _as_written(before)
        )
        assert {k: v for k, v in before.items() if k != "frames"}.keys() == page.keys()
        assert script.endswith(animation_player_post_script(fig))

    def test_a_static_figure_has_no_page_of_its_own(self):
        words, fixations = _demo()
        static = api.plot_scanpath(words, fixations, *LONGEST)
        assert replay_page(static) is None
        assert replay_page(static.to_dict()) is None


class TestEverySurfaceCarriesThePackedFrames:
    def test_the_embed_the_download_and_save_figure(self, tmp_path):
        fig = _replay("single")
        _page, script = replay_page(fig)
        embed = tabs._true_scale_plot_html(fig, key="k")
        download = tabs._animation_html(fig)
        path = api.save_figure(fig, tmp_path / "replay.html")
        saved = path.read_text(encoding="utf-8")
        for html in (embed, download, saved):
            assert "var packed = [" in html
            assert "Plotly.addFrames('" not in html
            # One replay, one serialization: the three carry the same frames.
            packed = re.search(r"var packed = (\[.*?\]);\n", html).group(1)
            assert packed == re.search(r"var packed = (\[.*?\]);\n", script).group(1)
        # The cached view's dict path writes the same markup as the figure path.
        assert (
            tabs._true_scale_plot_html(fig, key="k", figure_dict=fig.to_dict()) == embed
        )
        # A full page names its div with a fresh uuid each time.
        uuid = re.compile(
            r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
        )
        assert uuid.sub("id", tabs._animation_html(fig.to_dict())) == uuid.sub(
            "id", download
        )


class TestThePageDrawsTheToolbarAboveTheFigure:
    """The figure keeps Plotly's own transport controls in a band above the
    plot, for `fig.show()`. A page hides them, takes the band back — so the
    replay's plot is the static figure's size — and the player draws its
    compact toolbar above the figure instead."""

    def test_the_page_is_the_static_figures_size(self):
        words, fixations = _demo()
        static = api.plot_scanpath(words, fixations, *LONGEST)
        fig = _replay("longest")
        page, _script = replay_page(fig)
        layout = page["layout"]
        assert (layout["width"], layout["height"]) == (
            static.layout.width,
            static.layout.height,
        )
        assert layout["margin"]["t"] == (static.layout.margin.t or 0)
        assert [m["visible"] for m in layout["updatemenus"]] == [False]
        assert [s["visible"] for s in layout["sliders"]] == [False]
        assert layout["meta"]["scanpath_toolbar"] == REPLAY_TOOLBAR_PX
        assert replay_page_box(fig) == (
            static.layout.width,
            static.layout.height,
            REPLAY_TOOLBAR_PX,
        )
        assert replay_page_box(fig.to_dict()) == replay_page_box(fig)
        # The figure itself keeps its controls and its band, for fig.show().
        assert fig.layout.height == static.layout.height + (
            CONTROLS_MARGIN_PX + _CONTROLS_SAFETY_PX
        )
        assert fig.layout.updatemenus[0].visible is not False
        assert "scanpath_toolbar" not in fig.layout.meta

    def test_a_title_stays_above_the_plot(self):
        words, fixations = _demo()
        fig = api.animate_scanpath(words, fixations, *LONGEST, title="A title")
        page, _script = replay_page(fig)
        layout = page["layout"]
        assert layout["title"]["text"] == "A title"
        assert layout["margin"]["t"] == fig.layout.margin.t - CONTROLS_MARGIN_PX > 0
        assert layout["height"] == fig.layout.height - (
            CONTROLS_MARGIN_PX + _CONTROLS_SAFETY_PX
        )

    def test_a_legend_above_the_plot_keeps_its_own_room(self):
        # A legend moved above the plot grows the figure past the controls'
        # band, so the page, which takes the band back, still has room for it.
        words, fixations = _demo()
        pid_b, tid_b = "l7_183", "l7_183_2_2_2_Adv"
        kwargs = dict(trial_b=(pid_b, tid_b), fixation_index_range=(1, 20))
        plain = api.animate_scanpath(words, fixations, *LONGEST, **kwargs)
        above = api.animate_scanpath(
            words,
            fixations,
            *LONGEST,
            legend_layout={
                "compare": {
                    "position": "top-center-outside",
                    "arrangement": "stacked",
                    "size": 40,
                }
            },
            **kwargs,
        )
        grown = above.layout.margin.t - plain.layout.margin.t
        assert grown > 0
        page, _script = replay_page(above)
        assert page["layout"]["margin"]["t"] == pytest.approx(grown)

    def test_toolbar_false_keeps_the_figures_own_controls(self):
        fig = _replay("longest")
        page, _script = replay_page(fig, toolbar=False)
        layout = page["layout"]
        assert layout["height"] == fig.layout.height
        assert "visible" not in layout["updatemenus"][0]
        assert "scanpath_toolbar" not in layout["meta"]

    def test_the_app_embed_leaves_a_slot_above_the_figure(self):
        fig = _replay("longest")
        width, height, toolbar = replay_page_box(fig)
        html, iframe_height = tabs._true_scale_html(
            "<div></div>",
            key="k",
            width=width,
            height=height,
            max_height=None,
            zoomable=True,
            fit_window=True,
            toolbar=toolbar,
        )
        slot = html.index('<div id="truescale-k-transport" style="height:32px;')
        fit = html.index('id="fit-k"')
        # The zoom buttons end the toolbar row, not float over the plot's
        # top-left, where the title or the legend is.
        zoom = html.index('id="zoombar-k"')
        assert slot < zoom < fit
        assert "order:99;" in html[zoom : html.index(">", zoom)]
        assert "position:absolute" not in html[zoom : html.index(">", zoom)]
        assert "var BAR = 32;" in html
        assert iframe_height == height + 12 + REPLAY_TOOLBAR_PX
        static_html, static_height = tabs._true_scale_html(
            "<div></div>",
            key="k",
            width=width,
            height=height,
            max_height=None,
            zoomable=True,
        )
        assert '<div id="truescale-k-transport"' in static_html
        assert "var BAR = 32;" in static_html
        zoom = static_html.index('id="zoombar-k"')
        assert (
            "position:absolute" not in static_html[zoom : static_html.index(">", zoom)]
        )
        assert static_height == height + 12 + 32

    def test_a_first_replay_reserves_the_toolbar_not_the_band(self):
        from scanpath_studio.ui import loading

        width, height = loading.estimate_plot_size(2560, 1440)
        assert loading.estimate_plot_size(2560, 1440, animation=True) == (
            width,
            height + REPLAY_TOOLBAR_PX,
        )
