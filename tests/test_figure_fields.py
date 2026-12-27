"""The figure's fields are described once, in `figure_fields.FIELDS`: every
list of options the surfaces read is derived from it."""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path
from typing import ClassVar

import pytest

from scanpath_studio import api, cli
from scanpath_studio.figures.code_snippet import FIELD_FLAGS, field_flag
from scanpath_studio.figures.figure_fields import (
    BY_NAME,
    FIELDS,
    INDEX_LABEL_OPTIONS,
    MARK_OPACITIES,
    REPLAY,
    Choice,
    FigureSettings,
    Number,
    Pair,
    Switch,
    accepted,
    bounds,
    default,
    drawn_in,
    parse_all,
)


def test_every_figure_setting_is_described_once_in_its_order():
    assert [f.name for f in FIELDS] == [f.name for f in fields(FigureSettings)]
    assert len(BY_NAME) == len(FIELDS)


def test_every_listed_option_is_a_field_its_builder_accepts():
    # The second scanpath's tables are data, not settings.
    tables = {"words_b", "fixations_b"}
    for builder in ("static", "comparison", "animation"):
        assert set(api.figure_options(builder)) - tables <= set(accepted(builder))


@pytest.fixture(scope="module")
def render_parser():
    return cli._render_parser()


@pytest.mark.parametrize("name", FIELD_FLAGS)
def test_a_generated_render_flag_reads_its_fields_values(name, render_parser):
    """Left out, a generated flag hands the builder nothing. A switch sets
    either value explicitly; a choice's takes each value
    as the field stores it (``Word boxes``) and each alias; a bounded number's
    takes both ends of its range and refuses past them; any other takes its
    field's default."""
    option = BY_NAME[name]
    flag = field_flag(name)
    replay_only = option.views <= REPLAY
    value = default(name)

    def handed(*argv: str) -> dict[str, object]:
        args = render_parser.parse_args(list(argv))
        return cli._field_flag_values(args, replay_only=replay_only)

    assert option.help
    assert handed() == {}
    match option:
        case Switch():
            assert handed(flag) == {name: True}
            assert handed("--no-" + flag[2:]) == {name: False}
        case Choice(values=values, aliases=aliases):
            for text, meant in {**dict(zip(values, values)), **aliases}.items():
                assert handed(flag, text) == {name: meant}, text
        case Number(bounds=(lo, hi)):
            assert handed(flag, f"{lo:g}") == {name: lo}
            assert handed(flag, f"{hi:g}") == {name: hi}
            for outside in (lo - 1, hi + 1):
                with pytest.raises(SystemExit):
                    handed(flag, f"{outside:g}")
        case Pair() if value is not None:
            assert handed(flag, *map(str, value)) == {name: tuple(value)}
        case _ if value not in (None, ""):
            assert handed(flag, str(value)) == {name: value}


@pytest.mark.parametrize(
    ("argv", "dest", "expected"),
    [
        (["--title-size", "12.0"], "title_font_size", 12),
        (["--caption-size", "9"], "caption_font_size", 9),
        (["--heatmap-sigma", "4"], "heatmap_sigma_px", 4.0),
        (["--snap-position", "-0.5"], "fixation_snap_position", -0.5),
        (["--playback-speed", "2"], "playback_speed", 2.0),
        (["--compare-layout", "Side by side"], "compare_layout", "side-by-side"),
        (["--compare-layout", "side_by_side"], "compare_layout", "side-by-side"),
        (["--compare-stimulus", "B"], "compare_stimulus", "b"),
    ],
)
def test_a_hand_written_figure_flag_reads_its_value_as_its_field_does(
    argv, dest, expected, render_parser
):
    value = getattr(render_parser.parse_args(argv), dest)
    assert value == expected
    assert type(value) is type(expected)


@pytest.mark.parametrize(
    ("argv", "field", "value"),
    [
        (
            ["--saccade-arcs", "--saccade-render-mode", "straight"],
            "saccade_render_mode",
            "Straight",
        ),
        (
            ["--saccade-render-mode", "straight", "--saccade-arcs"],
            "saccade_render_mode",
            "Arc",
        ),
        (
            ["--saccade-color-mode", "one-color", "--saccade-color-by-type"],
            "saccade_color_mode",
            "By type",
        ),
        (
            ["--saccade-color-by-type", "--saccade-color-mode", "one-color"],
            "saccade_color_mode",
            "One color",
        ),
        (
            ["--saccade-color-by-type", "--saccade-color-by-direction"],
            "saccade_color_mode",
            "By type",
        ),
    ],
)
def test_released_saccade_shortcuts_and_explicit_modes(
    argv, field, value, render_parser
):
    assert cli._figure_overrides(render_parser.parse_args(argv)) == {field: value}


def test_a_blank_generated_flag_leaves_the_default_or_asks_for_none(render_parser):
    """A blank colour or colouring column is no request; a blank heatmap
    column or title is the option's own ``None``."""
    args = render_parser.parse_args(
        [
            *("--color-by", "", "--fixation-color", "", "--saccade-color", ""),
            *("--heatmap-column", "", "--heatmap-title", ""),
        ]
    )
    assert cli._field_flag_values(args, replay_only=False) == {
        "heatmap_column": None,
        "heatmap_title": None,
    }


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--marker-size-range", "8.0", "24"], (8, 24)),
        (["--fixation-color-range", "-5", "2.5"], (-5.0, 2.5)),
    ],
)
def test_a_pair_flag_reads_its_two_numbers(argv, expected, render_parser):
    name = argv[0][2:].replace("-", "_")
    values = cli._field_flag_values(render_parser.parse_args(argv), replay_only=False)
    assert values == {name: expected}
    assert [type(v) for v in values[name]] == [type(v) for v in expected]


@pytest.mark.parametrize(
    "argv",
    [
        ["--marker-size-range", "8.5", "24"],
        ["--marker-duration-range", "nan", "600"],
        ["--heatmap-color-range", "0", "inf"],
    ],
)
def test_a_pair_flag_refuses_what_a_number_flag_refuses(argv, render_parser, capsys):
    with pytest.raises(SystemExit):
        render_parser.parse_args(argv)
    assert argv[0][2:].replace("-", "_") in capsys.readouterr().err


@pytest.mark.parametrize("name", [*INDEX_LABEL_OPTIONS, *MARK_OPACITIES])
def test_a_style_flags_help_names_the_fields_default(name):
    option = BY_NAME[name]
    value = default(name)
    shown = f"{value:g}" if isinstance(value, float) else str(value)
    assert f"(default: {shown})" in option.help


def test_a_flag_outside_the_fields_bounds_is_refused_quoting_what_was_typed(capsys):
    _, hi = bounds("fixation_opacity")
    typed = f"{hi + 1:g}"
    with pytest.raises(SystemExit):
        cli._render_parser().parse_args(["--fixation-opacity", typed])
    assert (
        f"fixation_opacity: expected 0 to 1, got {typed!r}" in capsys.readouterr().err
    )


@pytest.mark.parametrize(
    ("field", "limits"),
    [
        ("title_font_size", (8, 48)),
        ("caption_font_size", (6, 36)),
        ("stimulus_image_opacity", (0.1, 1.0)),
        ("raw_gaze_marker_size", (1, 12)),
        ("raw_gaze_opacity", (0.1, 1)),
        ("heatmap_opacity", (0.05, 1)),
        ("saccade_arrow_size", (4, 40)),
        ("saccade_width", (0.5, 10)),
        ("fixation_outline_width", (0, 5)),
        ("coordinate_grid_font_size", (6, 36)),
        *(
            (f"{bar}_colorbar_{name}", limits)
            for bar in ("heatmap", "fixation", "raw_gaze")
            for name, limits in (
                ("tickangle", (-90, 90)),
                ("thickness", (4, 40)),
                ("length", (0.1, 1)),
            )
        ),
    ],
)
def test_scripts_and_links_enforce_the_published_ranges(field, limits):
    from scanpath_studio.figures.settings_kinds import read_link_value

    lo, hi = limits
    link_key = "stimulus_image_opacity" if field == "stimulus_image_opacity" else field

    def read_link(text: str) -> object:
        return read_link_value(link_key, text)[1]

    for value in (lo, hi):
        assert parse_all({field: value})[field] == read_link(str(value)) == value
    for outside in (lo - 1, hi + 1):
        with pytest.raises(ValueError, match=field):
            parse_all({field: outside})
        with pytest.raises(ValueError, match=field):
            read_link(str(outside))


def test_the_still_comparison_draws_no_raw_gaze_style_and_a_replay_no_heatmap():
    assert "raw_gaze_color" not in drawn_in(["raw_gaze_color"], "comparison")
    assert drawn_in(["show_heatmap", "show_raw_gaze"], "replay") == {"show_raw_gaze"}
    assert drawn_in(["show_heatmap"], "static") == {"show_heatmap"}


def test_every_bounded_number_holds_its_default():
    for option in FIELDS:
        if (
            isinstance(option, Number)
            and option.bounds
            and default(option.name) is not None
        ):
            lo, hi = option.bounds
            assert lo <= default(option.name) <= hi, option.name


@pytest.mark.parametrize(
    "flag", ["--fixation-index-font-size", "--title-size", "--caption-size"]
)
@pytest.mark.parametrize("text", ["inf", "1e400", "nan", "12.5", "big"])
def test_a_whole_number_flag_refuses_anything_but_a_whole_number(flag, text):
    with pytest.raises(SystemExit):
        cli._render_parser().parse_args([flag, text])


@pytest.mark.parametrize(
    "flag",
    ["--saccade-width", "--heatmap-sigma", "--snap-position", "--playback-speed"],
)
@pytest.mark.parametrize("text", ["inf", "-inf", "nan", "big"])
def test_a_number_flag_refuses_anything_but_a_finite_number(flag, text):
    # `flag=value`, so argparse hands "-inf" to the flag rather than reading it
    # as an option of its own.
    with pytest.raises(SystemExit):
        cli._render_parser().parse_args([f"{flag}={text}"])


@pytest.mark.parametrize(
    "flag",
    [
        "--word-box-line-opacity",
        "--word-box-fill-opacity",
        "--raw-gaze-opacity",
        "--heatmap-opacity",
        "--stimulus-image-opacity",
    ],
)
def test_every_layer_opacity_flag_refuses_a_value_above_one(flag):
    with pytest.raises(SystemExit):
        cli._render_parser().parse_args([flag, "1.5"])


@pytest.mark.parametrize(
    "key", ["fixation_opacity", "word_box_line_opacity", "word_box_fill_opacity"]
)
def test_a_style_opacity_outside_0_1_is_refused_naming_its_side_and_key(key):
    with pytest.raises(ValueError, match=rf"^style_b {key}: expected 0 to 1"):
        parse_all({"style_b": {key: 5}})


def test_each_builder_takes_and_each_view_draws_the_recorded_fields():
    """A field's ``views`` decide what each builder accepts and what each view
    draws. The golden file records both, so a changed ``views`` shows up here;
    rewrite the file only when the change is meant."""
    golden = json.loads(
        (Path(__file__).parent / "figure_views_golden.json").read_text()
    )
    names = [f.name for f in FIELDS]
    for builder, expected in golden["accepted"].items():
        assert list(accepted(builder)) == expected, builder
    for view, expected in golden["drawn_in"].items():
        assert sorted(drawn_in(names, view)) == expected, view


class TestSettingsAreReadWhenBuilt:
    """`FigureSettings.from_mapping` reads every value it is given, so a
    script hears of a bad value where it passed it."""

    CANVAS: ClassVar[dict[str, int]] = {
        "canvas_width": 200,
        "canvas_height": 100,
        "base_font_size": 16,
    }

    def test_a_choice_in_any_spelling_is_stored_as_the_builders_compare_it(self):
        settings = FigureSettings.from_mapping(
            {**self.CANVAS, "heatmap_style": "smoothed"}
        )
        assert settings.heatmap_style == "Smoothed"
        assert settings.with_overrides(heatmap_style="word boxes").heatmap_style == (
            "Word boxes"
        )

    @pytest.mark.parametrize("via", ["mapping", "override", "instance override"])
    def test_a_value_out_of_range_fails_construction_naming_the_field(self, via):
        bad = {"heatmap_opacity": 3}
        build = {
            "mapping": lambda: FigureSettings.from_mapping({**self.CANVAS, **bad}),
            "override": lambda: FigureSettings.from_mapping(self.CANVAS, **bad),
            "instance override": lambda: FigureSettings(**self.CANVAS).with_overrides(
                **bad
            ),
        }[via]
        with pytest.raises(ValueError, match="heatmap_opacity: expected 0.05 to 1"):
            build()

    def test_a_style_key_is_read_as_the_field_it_stands_for(self):
        with pytest.raises(ValueError, match="style_b fixation_opacity"):
            FigureSettings.from_mapping(
                {**self.CANVAS, "style_b": {"fixation_opacity": 2}}
            )


def test_a_hand_built_settings_object_is_read_too():
    """`FigureSettings(...)` reads its values as `from_mapping` does."""
    canvas = {"canvas_width": 200, "canvas_height": 100, "base_font_size": 16}
    assert (
        FigureSettings(**canvas, heatmap_style="smoothed").heatmap_style == "Smoothed"
    )
    with pytest.raises(ValueError, match="heatmap_opacity"):
        FigureSettings(**canvas, heatmap_opacity=3)


def test_reading_built_settings_again_changes_nothing():
    """`with_overrides` of a settings object's own values gives it back."""
    from dataclasses import asdict

    settings = FigureSettings(
        canvas_width=200, canvas_height=100, base_font_size=16, heatmap_style="smoothed"
    )
    assert settings.with_overrides(**asdict(settings)) == settings
