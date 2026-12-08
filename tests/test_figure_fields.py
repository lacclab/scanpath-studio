"""The figure's fields are described once, in `figure_fields.FIELDS`: every
list of options the surfaces read is derived from it."""

from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path

import pytest

from scanpath_studio import api, cli
from scanpath_studio.code_snippet import FIELD_FLAGS, field_flag
from scanpath_studio.figure_fields import (
    BY_NAME,
    FIELDS,
    INDEX_LABEL_OPTIONS,
    MARK_OPACITIES,
    Choice,
    FigureSettings,
    Number,
    accepted,
    bounds,
    cli_choice,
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
def test_a_generated_render_flag_takes_the_fields_values(name, render_parser):
    option = BY_NAME[name]
    action = next(
        a for a in render_parser._actions if field_flag(name) in a.option_strings
    )
    assert action.help == option.help
    assert option.help
    if isinstance(option, Choice):
        assert tuple(action.choices) == tuple(map(cli_choice, option.values))
    assert render_parser.parse_args([]).__dict__[name] is None


def test_a_blank_generated_flag_leaves_the_default_or_asks_for_none(render_parser):
    """A blank colour or colouring column is no request; a blank heatmap
    column or title is the option's own ``None``."""
    args = render_parser.parse_args(
        [
            *("--color-by", "", "--fixation-color", "", "--saccade-color", ""),
            *("--word-heatmap-col", "", "--word-heatmap-title", ""),
        ]
    )
    assert cli._field_flag_values(args, replay_only=False) == {
        "word_heatmap_col": None,
        "word_heatmap_title": None,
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
        ["--heatmap-range", "0", "inf"],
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


def test_a_flag_outside_the_fields_bounds_is_refused(capsys):
    _, hi = bounds("fixation_opacity")
    with pytest.raises(SystemExit):
        cli._render_parser().parse_args(["--fixation-opacity", str(hi + 1)])
    assert "fixation_opacity" in capsys.readouterr().err


def test_the_still_comparison_draws_no_raw_gaze_style_and_a_replay_no_heatmap():
    assert "raw_gaze_color" not in drawn_in(["raw_gaze_color"], "comparison")
    assert not drawn_in(["show_heatmap", "show_raw_gaze"], "replay")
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


@pytest.mark.parametrize("text", ["inf", "1e400", "nan", "12.5", "big"])
def test_a_whole_number_flag_refuses_anything_but_a_whole_number(text):
    with pytest.raises(SystemExit):
        cli._render_parser().parse_args(["--order-font-size", text])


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


@pytest.mark.parametrize("key", ["opacity", "box_line_opacity", "box_fill_opacity"])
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
