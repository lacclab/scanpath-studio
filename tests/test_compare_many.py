"""Comparing more than two scanpaths: A, B and up to two more (C, D).

The figure builders take the readings after B as ``extra_trials`` (the static
comparison) or ``fixations_extra`` / ``words_extra`` (the co-animation), and
each scanpath after B reads its settings from the ``*_extra`` fields of
``FigureSettings`` exactly as B reads its ``*_b`` ones.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio.figures.figure_style import (
    COMPARISON_PALETTE,
    MAX_COMPARE_SCANPATHS,
)
from scanpath_studio.figures.plots import (
    make_comparison_figure,
    make_scanpath_animation,
)

READERS = ("p1", "p2", "p3", "p4")


def _words(participant: str, *, x0: float = 100.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": [participant] * 3,
            "trial_id": ["t1"] * 3,
            "word_id": [0, 1, 2],
            "x": [x0, x0 + 100.0, x0 + 200.0],
            "y": [50.0] * 3,
            "width": [90.0] * 3,
            "height": [40.0] * 3,
            "text": ["alpha", "beta", "gamma"],
            "text_id": ["para1"] * 3,
        }
    )


def _fixations(participant: str, *, shift: float = 0.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "participant_id": [participant] * 3,
            "trial_id": ["t1"] * 3,
            "x": [120.0 + shift, 220.0 + shift, 320.0 + shift],
            "y": [70.0] * 3,
            "duration_ms": [200.0, 250.0, 180.0],
            "timestamp_ms": [0.0, 300.0, 700.0],
            "order_in_trial": [1, 2, 3],
            "word_id": [0, 1, 2],
        }
    )


def _frames(n: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    readers = READERS[:n]
    words = pd.concat([_words(p) for p in readers], ignore_index=True)
    fixations = pd.concat(
        [_fixations(p, shift=5.0 * i) for i, p in enumerate(readers)],
        ignore_index=True,
    )
    return words, fixations


def _compare(n: int, **overrides):
    words, fixations = _frames(n)
    trials = [(p, "t1") for p in READERS[:n]]
    kwargs = dict(canvas_width=800, canvas_height=400, base_font_size=12)
    kwargs.update(overrides)
    return make_comparison_figure(
        words, fixations, trials[0], trials[1], extra_trials=trials[2:], **kwargs
    )


def _markers(fig):
    return [t for t in fig.data if t.mode and t.mode.startswith("markers")]


@pytest.mark.parametrize("n", [3, 4])
def test_overlay_draws_one_scanpath_per_reading_in_its_palette_colour(n):
    markers = _markers(_compare(n))
    assert [m.marker.color for m in markers] == COMPARISON_PALETTE[:n]


@pytest.mark.parametrize("layout", ["side_by_side", "stacked"])
@pytest.mark.parametrize("n", [3, 4])
def test_split_layouts_give_each_reading_its_own_titled_panel(layout, n):
    fig = _compare(n, layout=layout)
    axes = [key for key in fig.layout.to_plotly_json() if key.startswith("xaxis")]
    assert len(axes) == n
    titles = [a.text for a in fig.layout.annotations if " · " in (a.text or "")]
    assert [title.split(" · ")[0] for title in titles] == list("ABCD"[:n])
    assert len(_markers(fig)) == n


def test_side_by_side_panels_sit_in_one_row_and_stacked_in_one_column():
    row = _compare(3, layout="side_by_side")
    column = _compare(3, layout="stacked")
    # Both fit the same monitor width; the column is the taller.
    assert column.layout.height > row.layout.height
    domains = [row.layout[f"xaxis{s}"].domain for s in ("", "2", "3")]
    assert [d[0] for d in domains] == sorted(d[0] for d in domains)


def test_overlay_heatmap_splits_each_word_box_into_one_strip_per_reading():
    fig = _compare(3, show_heatmap=True, heatmap_style="Word boxes")
    strips = [s for s in fig.layout.shapes if (s.name or "").endswith("heatmap")]
    # Three readings × three fixated words, each a third of its 90 px box.
    assert len(strips) == 9
    widths = {round(s.x1 - s.x0, 6) for s in strips}
    assert widths == {30.0}
    first_box = sorted((s.x0, s.x1) for s in strips if 100.0 <= s.x0 < 190.0)
    assert first_box == [(100.0, 130.0), (130.0, 160.0), (160.0, 190.0)]


def test_two_readings_keep_their_halves():
    fig = _compare(2, show_heatmap=True, heatmap_style="Word boxes")
    strips = [s for s in fig.layout.shapes if (s.name or "").endswith("heatmap")]
    first_box = sorted((s.x0, s.x1) for s in strips if 100.0 <= s.x0 < 190.0)
    assert first_box == [(100.0, 145.0), (145.0, 190.0)]


@pytest.mark.parametrize("side, reader", [("c", "p3"), ("d", "p4")])
def test_compare_stimulus_can_name_a_later_scanpath(side, reader):
    words, fixations = _frames(4)
    # Each reader's words sit in their own place, so the drawn boxes say whose.
    words = pd.concat(
        [_words(p, x0=100.0 + 1000.0 * i) for i, p in enumerate(READERS)],
        ignore_index=True,
    )
    fig = make_comparison_figure(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_trials=[("p3", "t1"), ("p4", "t1")],
        canvas_width=6000,
        canvas_height=400,
        base_font_size=12,
        compare_stimulus=side,
    )
    boxes = [s.x0 for s in fig.layout.shapes if s.name.endswith("word_boxes")]
    # Only the named reading's boxes: its three words, and no one else's.
    expected = 100.0 + 1000.0 * READERS.index(reader)
    assert sorted(boxes) == [expected, expected + 100.0, expected + 200.0]


def test_more_than_the_maximum_is_refused():
    words, fixations = _frames(4)
    extra = [(p, "t1") for p in READERS[2:]] + [("p5", "t1")]
    with pytest.raises(ValueError, match=str(MAX_COMPARE_SCANPATHS)):
        make_comparison_figure(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t1"),
            extra_trials=extra,
            canvas_width=800,
            canvas_height=400,
            base_font_size=12,
        )


def test_each_later_scanpath_wears_its_own_style():
    fig = _compare(3, styles_extra=({"fixation_color": "#123456"},))
    assert [m.marker.color for m in _markers(fig)] == [
        *COMPARISON_PALETTE[:2],
        "#123456",
    ]


def test_a_later_panel_on_its_own_screen_is_framed_on_that_screen():
    shared = _compare(3, layout="side_by_side", fit_to_monitor=True)
    own = _compare(
        3,
        layout="side_by_side",
        fit_to_monitor=True,
        canvases_extra=((1600, 400),),
    )
    assert list(shared.layout.xaxis3.range) == list(shared.layout.xaxis.range)
    assert own.layout.xaxis3.range[1] > own.layout.xaxis.range[1]


def test_co_animation_replays_every_scanpath_on_one_clock():
    words, _ = _frames(1)
    fig = make_scanpath_animation(
        words,
        _fixations("p1"),
        fixations_b=_fixations("p2", shift=5.0),
        fixations_extra=[_fixations("p3", shift=10.0)],
        labels_extra=("Third reader",),
        canvas_width=800,
        canvas_height=400,
        base_font_size=12,
    )
    names = ("Scanpath A", "Scanpath B", "Third reader")
    trails = [t for t in fig.data if t.name in names]
    assert [t.name for t in trails] == list(names)
    assert [t.marker.color for t in trails] == COMPARISON_PALETTE[:3]


def test_co_animation_names_an_unlabelled_later_scanpath_by_its_letter():
    words, _ = _frames(1)
    fig = make_scanpath_animation(
        words,
        _fixations("p1"),
        fixations_b=_fixations("p2"),
        fixations_extra=[_fixations("p3"), _fixations("p4")],
        canvas_width=800,
        canvas_height=400,
        base_font_size=12,
    )
    names = {t.name for t in fig.data}
    assert {"Scanpath C", "Scanpath D"} <= names


def test_co_animation_filters_a_later_scanpath_by_its_own_flags():
    words, _ = _frames(1)
    stray = _fixations("p3")
    stray.loc[1, "y"] = 390.0  # far below the text
    flags = {"oob": {"mode": "Hide"}}
    kept = make_scanpath_animation(
        words,
        _fixations("p1"),
        fixations_b=_fixations("p2"),
        fixations_extra=[stray],
        words_extra=[_words("p3")],
        canvas_width=800,
        canvas_height=400,
        base_font_size=12,
    )
    hidden = make_scanpath_animation(
        words,
        _fixations("p1"),
        fixations_b=_fixations("p2"),
        fixations_extra=[stray],
        words_extra=[_words("p3")],
        fixation_flags_extra=(flags,),
        canvas_width=800,
        canvas_height=400,
        base_font_size=12,
    )

    def c_points(fig):
        trail = next(t for t in fig.data if t.name == "Scanpath C")
        return len(trail.x)

    assert c_points(hidden) == c_points(kept) - 1


# -- The headless API ---------------------------------------------------------


def _api_frames():
    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot

    words, fixations = _frames(3)
    setup = SetupSnapshot(
        canvas_width=800, canvas_height=400, screen_provenance=Provenance.MEASURED
    )
    return words, fixations, setup


def _trace_names(fig):
    return [t.name for t in _markers(fig)]


def test_api_compares_three_readings_of_one_dataset():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[("p3", "t1")],
        setup=setup,
    )
    assert [m.marker.color for m in _markers(fig)] == COMPARISON_PALETTE[:3]


def test_api_draws_a_third_reading_from_another_dataset_namespaced():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    # The other dataset reuses A's own ids: only the namespace tells them apart.
    other_words, other_fix = _words("p1"), _fixations("p1", shift=40.0)
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[
            api.CompareScanpath(
                trial=("p1", "t1"),
                words=other_words,
                fixations=other_fix,
                dataset="Corpus Z",
                setup=setup,
            )
        ],
        setup=setup,
    )
    markers = _markers(fig)
    assert len(markers) == 3
    assert "Corpus Z" in markers[2].name
    # C is the other dataset's reading, shifted right, not A's drawn twice.
    assert min(markers[2].x) == pytest.approx(min(markers[0].x) + 40.0)


def test_api_keeps_a_repeated_reading_apart():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[("p1", "t1")],
        setup=setup,
    )
    markers = _markers(fig)
    assert [len(m.x) for m in markers] == [3, 3, 3]
    assert markers[0].name == markers[2].name


def test_api_refuses_an_overlay_onto_a_later_reading_on_another_screen():
    from scanpath_studio import api
    from scanpath_studio.dataio.experimental_setup import (
        IncomparableScreensError,
        Provenance,
        SetupSnapshot,
    )

    words, fixations, setup = _api_frames()
    other = SetupSnapshot(
        canvas_width=1920, canvas_height=1080, screen_provenance=Provenance.MEASURED
    )
    extra = api.CompareScanpath(
        trial=("p9", "t1"),
        words=_words("p9"),
        fixations=_fixations("p9"),
        setup=other,
    )
    with pytest.raises(IncomparableScreensError):
        api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t1"),
            extra_scanpaths=[extra],
            setup=setup,
        )
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[extra],
        setup=setup,
        layout="side_by_side",
    )
    assert len(_markers(fig)) == 3


def test_api_refuses_more_than_four():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    with pytest.raises(ValueError, match="at most"):
        api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t1"),
            extra_scanpaths=[("p3", "t1")] * 3,
            setup=setup,
        )


def test_api_styles_and_labels_a_later_reading():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[
            api.CompareScanpath(trial=("p3", "t1"), style={"fixation_color": "#00aa00"})
        ],
        labels=("first", "second", "third"),
        setup=setup,
    )
    markers = _markers(fig)
    assert [m.name for m in markers] == ["first", "second", "third"]
    assert markers[2].marker.color == "#00aa00"


def test_api_co_animates_three_readings():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fig = api.animate_scanpath(
        words,
        fixations,
        "p1",
        "t1",
        trial_b=("p2", "t1"),
        extra_scanpaths=[api.CompareScanpath(trial=("p3", "t1"), label="Third")],
        setup=setup,
        show_legend=True,
    )
    names = {t.name for t in fig.data}
    assert {"Scanpath A", "Scanpath B", "Third"} <= names


def test_api_co_animation_needs_b_before_extras():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    with pytest.raises(ValueError, match="no scanpath B"):
        api.animate_scanpath(
            words,
            fixations,
            "p1",
            "t1",
            extra_scanpaths=[("p3", "t1")],
            setup=setup,
        )


def test_api_co_animation_discloses_a_later_readings_window():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fig = api.animate_scanpath(
        words,
        fixations,
        "p1",
        "t1",
        trial_b=("p2", "t1"),
        extra_scanpaths=[
            api.CompareScanpath(trial=("p3", "t1"), fixation_index_range=(1, 2))
        ],
        setup=setup,
    )
    texts = " ".join(a.text or "" for a in fig.layout.annotations)
    assert "fixation subset" in texts


def test_api_draws_a_later_reading_without_fixations_without_a_scanpath(caplog):
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fixations = fixations[fixations["participant_id"] != "p3"]
    with caplog.at_level("WARNING", logger="scanpath_studio.api"):
        fig = api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t1"),
            extra_scanpaths=[("p3", "t1")],
            setup=setup,
        )
    assert "scanpath C" in caplog.text
    assert len(_markers(fig)) == 2


def test_api_co_animation_leaves_out_a_later_reading_without_fixations():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fixations = fixations[fixations["participant_id"] != "p3"]
    with pytest.warns(UserWarning, match="Scanpath C has no fixations"):
        fig = api.animate_scanpath(
            words,
            fixations,
            "p1",
            "t1",
            trial_b=("p2", "t1"),
            extra_scanpaths=[("p3", "t1")],
            setup=setup,
            show_legend=True,
        )
    assert "Scanpath C" not in {t.name for t in fig.data}


def test_api_refuses_an_extra_that_is_not_a_pair():
    from scanpath_studio import api

    words, fixations, _setup = _api_frames()
    with pytest.raises(TypeError, match=r"extra_scanpaths\[0\]"):
        api.compare_scanpaths(
            words, fixations, ("p1", "t1"), ("p2", "t1"), extra_scanpaths=["p3"]
        )
    with pytest.raises(ValueError, match=r"extra_scanpaths\[0\] must be"):
        api.compare_scanpaths(
            words, fixations, ("p1", "t1"), ("p2", "t1"), extra_scanpaths=[("p3",)]
        )


SAMPLE_A = ("l37_273", "l37_273_2_1_1_Ele")
SAMPLE_B = ("l7_183", "l7_183_2_1_1_Ele")
SAMPLE_C = ("l37_273", "l37_273_2_1_2_Ele")
SAMPLE_D = ("l7_183", "l7_183_2_1_2_Ele")


def _render_four(tmp_path, monkeypatch, *extra_argv: str) -> list:
    from scanpath_studio import api, cli

    built = []
    real = api.compare_scanpaths
    monkeypatch.setattr(
        api,
        "compare_scanpaths",
        lambda *a, **k: built.append(real(*a, **k)) or built[-1],
    )
    cli.render(
        [
            "--sample",
            "-p",
            SAMPLE_A[0],
            "-t",
            SAMPLE_A[1],
            "--compare-participant",
            SAMPLE_B[0],
            "--compare-trial",
            SAMPLE_B[1],
            "--compare-extra",
            ":".join(SAMPLE_C),
            "--compare-extra",
            ":".join(SAMPLE_D),
            *extra_argv,
            "-o",
            str(tmp_path / "four.html"),
        ]
    )
    return built


def test_render_compares_four_readings_side_by_side(tmp_path, monkeypatch):
    (fig,) = _render_four(tmp_path, monkeypatch, "--compare-layout", "side-by-side")
    titles = [a.text for a in fig.layout.annotations if a.text]
    assert sum(text.startswith(("A", "B", "C", "D")) for text in titles) >= 4
    assert len(_markers(fig)) == 4


def test_render_prints_a_recipe_that_names_c_and_d(tmp_path, monkeypatch, capsys):
    import shlex

    from scanpath_studio import cli

    _render_four(tmp_path, monkeypatch, "--print-code", "cli")
    recipe = capsys.readouterr().out
    assert "--compare-extra l37_273:l37_273_2_1_2_Ele" in recipe
    assert "--compare-extra l7_183:l7_183_2_1_2_Ele" in recipe
    argv = shlex.split(recipe.replace(chr(92) + chr(10), " "), comments=True)
    cli.render(argv[2:])
    _render_four(tmp_path, monkeypatch, "--print-code", "python")
    assert (
        "extra_scanpaths=[('l37_273', 'l37_273_2_1_2_Ele')" in capsys.readouterr().out
    )


def test_figure_code_writes_c_and_d_as_render_does(tmp_path, monkeypatch, capsys):
    from scanpath_studio import api

    _render_four(
        tmp_path,
        monkeypatch,
        *("--palette", "print", "--style-c", "fixation_color=#112233"),
        *("--compare-extra-label", "", "--compare-extra-label", "Fourth"),
        *("--fixation-index-range-c", "2:3", "--fixation-flags-d", "long=hide"),
        *("--print-code", "both"),
    )
    written = api.figure_code(
        kind="comparison",
        participant=SAMPLE_A[0],
        trial=SAMPLE_A[1],
        compare=SAMPLE_B,
        compare_extras=[
            {
                "trial": SAMPLE_C,
                "style": {"fixation_color": "#112233"},
                "fixation_index_range": (2, 3),
            },
            {
                "trial": SAMPLE_D,
                "label": "Fourth",
                "fixation_flags": {"long": {"mode": "Hide"}},
            },
        ],
        palette="print",
        flavor="both",
        output=str(tmp_path / "four.html"),
    )
    assert written.strip() in capsys.readouterr().out


def _marker_colors(fig) -> list:
    return [str(trace.marker.color) for trace in _markers(fig)]


@pytest.mark.parametrize("language", ["cli", "python"])
def test_a_printed_recipe_keeps_c_and_d_in_the_palette(
    tmp_path, monkeypatch, capsys, language
):
    import shlex

    import scanpath_studio as sps
    from scanpath_studio import cli

    built = _render_four(tmp_path, monkeypatch, "--palette", "print")
    expected = _marker_colors(built[-1])
    _render_four(tmp_path, monkeypatch, "--palette", "print", "--print-code", language)
    recipe = capsys.readouterr().out
    if language == "cli":
        cli.render(
            shlex.split(recipe.replace(chr(92) + chr(10), " "), comments=True)[2:]
        )
    else:
        monkeypatch.setattr(sps, "save_figure", lambda *a, **k: None)
        monkeypatch.chdir(tmp_path)
        exec(compile(recipe, "recipe", "exec"), {})  # noqa: S102
    assert _marker_colors(built[-1]) == expected


def test_c_and_d_keep_every_fixation_under_a_window(tmp_path, monkeypatch):
    whole = [
        len(trace.x) for trace in _markers(_render_four(tmp_path, monkeypatch)[-1])
    ]
    built = _render_four(tmp_path, monkeypatch, "--fixation-index-range", "2:3")
    sizes = [len(trace.x) for trace in _markers(built[-1])]
    assert sizes[:2] == [2, 2]
    assert sizes[2:] == whole[2:]


@pytest.mark.parametrize("language", ["cli", "python"])
def test_style_c_and_d_restyle_them_and_survive_the_recipe(
    tmp_path, monkeypatch, capsys, language
):
    import shlex

    import scanpath_studio as sps
    from scanpath_studio import cli

    styles = (
        "--style-c",
        "fixation_color=#112233",
        "--style-d",
        "fixation_opacity=0.25",
    )
    built = _render_four(tmp_path, monkeypatch, *styles)
    markers = _markers(built[-1])
    assert str(markers[2].marker.color) == "#112233"
    assert markers[3].marker.opacity == 0.25
    expected = _marker_colors(built[-1])
    _render_four(tmp_path, monkeypatch, *styles, "--print-code", language)
    recipe = capsys.readouterr().out
    if language == "cli":
        assert "--style-c 'fixation_color=#112233'" in recipe
        cli.render(
            shlex.split(recipe.replace(chr(92) + chr(10), " "), comments=True)[2:]
        )
    else:
        assert "style={'fixation_color': '#112233'}" in recipe
        monkeypatch.setattr(sps, "save_figure", lambda *a, **k: None)
        monkeypatch.chdir(tmp_path)
        exec(compile(recipe, "recipe", "exec"), {})  # noqa: S102
    assert _marker_colors(built[-1]) == expected
    assert _markers(built[-1])[3].marker.opacity == 0.25


@pytest.mark.parametrize("language", ["cli", "python"])
def test_c_and_d_take_their_own_window_and_filters(
    tmp_path, monkeypatch, capsys, language
):
    import shlex

    import scanpath_studio as sps
    from scanpath_studio import cli

    whole = [
        len(trace.x) for trace in _markers(_render_four(tmp_path, monkeypatch)[-1])
    ]
    own = ("--fixation-index-range-c", "2:3", "--fixation-flags-d", "long=hide")
    built = _render_four(tmp_path, monkeypatch, *own)
    sizes = [len(trace.x) for trace in _markers(built[-1])]
    assert sizes[:2] == whole[:2]
    assert sizes[2] == 2
    expected = sizes
    _render_four(tmp_path, monkeypatch, *own, "--print-code", language)
    recipe = capsys.readouterr().out
    if language == "cli":
        assert "--fixation-index-range-c 2:3" in recipe
        assert "--fixation-flags-d long=hide" in recipe
        cli.render(
            shlex.split(recipe.replace(chr(92) + chr(10), " "), comments=True)[2:]
        )
    else:
        assert "fixation_index_range=(2, 3)" in recipe
        monkeypatch.setattr(sps, "save_figure", lambda *a, **k: None)
        monkeypatch.chdir(tmp_path)
        exec(compile(recipe, "recipe", "exec"), {})  # noqa: S102
    assert [len(trace.x) for trace in _markers(built[-1])] == expected


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--fixation-index-range-c", "1:2"], "needs a --compare-extra"),
        (["--compare-extra", "p:t"], "needs --compare-participant"),
        (["--compare-extra-screen", "s"], "needs --compare-extra"),
        (["--style-c", "fixation_color=#112233"], "needs a --compare-extra"),
    ],
)
def test_render_refuses_an_extra_without_b(tmp_path, argv, message):
    from scanpath_studio import cli

    with pytest.raises(SystemExit, match=message):
        cli.render(
            ["--sample", "-p", SAMPLE_A[0], "-t", SAMPLE_A[1], *argv]
            + ["-o", str(tmp_path / "x.html")]
        )


def test_api_print_palette_greys_every_later_scanpath():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[("p3", "t1")],
        setup=setup,
        palette="print",
    )
    colours = [m.marker.color for m in _markers(fig)]
    assert not set(colours) & set(COMPARISON_PALETTE), colours


def test_api_reads_a_later_style_as_b_style_is_read():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    with pytest.raises(
        ValueError, match=r"^Unknown extra_scanpaths\[0\]\.style saccade_style"
    ):
        api.compare_scanpaths(
            words,
            fixations,
            ("p1", "t1"),
            ("p2", "t1"),
            extra_scanpaths=[
                api.CompareScanpath(("p3", "t1"), style={"saccade_style": "bogus"})
            ],
            setup=setup,
        )
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[
            api.CompareScanpath(("p3", "t1"), style={"saccade_style": "Dash"})
        ],
        setup=setup,
    )
    assert len(_markers(fig)) == 3


def test_api_names_a_repeated_reading_left_out_of_labels_by_its_real_id():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[("p1", "t1")],
        labels=("x", "y"),
        setup=setup,
    )
    names = [m.name for m in _markers(fig)]
    assert names[:2] == ["x", "y"]
    assert "· C" not in names[2], names


def test_api_refuses_a_stimulus_letter_past_the_scanpaths_drawn():
    from scanpath_studio import api

    words, fixations, _setup = _api_frames()
    with pytest.raises(ValueError, match="names scanpath C"):
        api.compare_scanpaths(
            words, fixations, ("p1", "t1"), ("p2", "t1"), compare_stimulus="c"
        )


def test_api_names_a_later_reading_by_its_own_label():
    from scanpath_studio import api

    words, fixations, setup = _api_frames()
    fig = api.compare_scanpaths(
        words,
        fixations,
        ("p1", "t1"),
        ("p2", "t1"),
        extra_scanpaths=[api.CompareScanpath(trial=("p3", "t1"), label="third")],
        labels=("first", "second"),
        setup=setup,
    )
    assert [m.name for m in _markers(fig)] == ["first", "second", "third"]


def test_a_replay_of_four_lists_them_under_the_plot():
    words, _ = _frames(1)
    two = make_scanpath_animation(
        words,
        _fixations("p1"),
        fixations_b=_fixations("p2"),
        canvas_width=800,
        canvas_height=400,
        base_font_size=12,
        show_legend=True,
    )
    four = make_scanpath_animation(
        words,
        _fixations("p1"),
        fixations_b=_fixations("p2"),
        fixations_extra=[_fixations("p3"), _fixations("p4")],
        canvas_width=800,
        canvas_height=400,
        base_font_size=12,
        show_legend=True,
    )
    assert two.layout.legend.y > 0
    assert four.layout.legend.y < 0
    assert four.layout.margin.b > two.layout.margin.b
    assert four.layout.height - four.layout.margin.b == (
        two.layout.height - two.layout.margin.b
    )


@pytest.mark.parametrize("language", ["cli", "python"])
def test_a_printed_recipe_keeps_c_and_d_names(tmp_path, monkeypatch, capsys, language):
    import shlex

    import scanpath_studio as sps
    from scanpath_studio import cli

    named = ("--compare-extra-label", "", "--compare-extra-label", "Fourth")
    built = _render_four(tmp_path, monkeypatch, *named)
    expected = [trace.name for trace in _markers(built[-1])]
    assert expected[3] == "Fourth"
    _render_four(tmp_path, monkeypatch, *named, "--print-code", language)
    recipe = capsys.readouterr().out
    if language == "cli":
        cli.render(
            shlex.split(recipe.replace(chr(92) + chr(10), " "), comments=True)[2:]
        )
    else:
        monkeypatch.setattr(sps, "save_figure", lambda *a, **k: None)
        monkeypatch.chdir(tmp_path)
        exec(compile(recipe, "recipe", "exec"), {})  # noqa: S102
    assert [trace.name for trace in _markers(built[-1])] == expected
