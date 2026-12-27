"""An enumerated figure option takes any spelling of a choice (the app's
label, the CLI's flag value, any case) and refuses anything else, rather than
silently drawing the default."""

from __future__ import annotations

import pytest

import scanpath_studio as sps
from scanpath_studio.figures import figure_fields, plots


@pytest.fixture(scope="module")
def sample():
    return sps.load_sample_data(names="canonical")


@pytest.mark.parametrize(
    ("name", "spelling", "value"),
    [
        ("heatmap_norm", "log", "Log"),
        ("heatmap_norm", "LOG", "Log"),
        ("heatmap_style", "word-boxes", "Word boxes"),
        ("heatmap_style", "smoothed", "Smoothed"),
        ("critical_span_style", "mark-border", "Mark border"),
        ("critical_span_style", "mark_text", "Mark text"),
        ("critical_span_style", "none", "None"),
        ("critical_span_style", None, "None"),
        ("saccade_color_mode", "by-type", "By type"),
        ("saccade_color_mode", "by-direction", "Forward / regression"),
        ("raw_gaze_color_mode", "one-color", "One color"),
        ("raw_gaze_color_mode", "TIME", "By time"),
        ("saccade_render_mode", "arc", "Arc"),
        ("saccade_style", "Dashed", "dash"),
        ("saccade_style", "DOT", "dot"),
        ("marker_size_scale", "Linear", "linear"),
        ("fixation_colorbar_orientation", "horizontal", "Horizontal"),
        ("fixation_symbol", "Triangle-Up", "triangle-up"),
        ("color_by", "anything", "anything"),  # not enumerated: untouched
    ],
)
def test_option_values_take_any_spelling_of_a_choice(name, spelling, value):
    assert figure_fields.parse(name, spelling) == value


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("heatmap_norm", "logarithmic"),
        ("heatmap_style", "gaussian"),
        ("critical_span_style", "bold"),
        ("saccade_render_mode", "curvy"),
        ("saccade_style", "dashed-ish"),
        ("fixation_colorbar_orientation", "diagonal"),
    ],
)
def test_an_unknown_option_value_raises_listing_the_choices(name, bad):
    with pytest.raises(ValueError, match=rf"Unknown {name} '{bad}'; choose one of"):
        figure_fields.parse(name, bad)


def test_style_dicts_are_read_too():
    out = figure_fields.parse_all({"style_b": {"saccade_style": "Dotted"}})
    assert out["style_b"]["saccade_style"] == "dot"


def test_plot_scanpath_draws_the_cli_spelling_and_refuses_a_misspelling(sample):
    words, fixations = sample
    pid, tid = sps.list_trials(words, fixations).iloc[0]

    def heat(norm):
        fig = sps.plot_scanpath(
            words, fixations, pid, tid, show_heatmap=True, heatmap_norm=norm
        )
        return fig.to_json()

    assert heat("log") == heat("Log") != heat("Linear")
    with pytest.raises(ValueError, match="choose one of Linear, Log"):
        sps.plot_scanpath(words, fixations, pid, tid, heatmap_norm="logarithmic")


def test_figure_options_lists_the_accepted_values():
    options = sps.figure_options(choices=True)
    assert options["heatmap_norm"]["default"] == "Linear"
    assert options["heatmap_norm"]["choices"] == ("Linear", "Log")
    assert options["color_by"]["choices"] is None
    comparison = sps.figure_options("comparison", choices=True)
    animation = sps.figure_options("animation", choices=True)
    assert animation["gaze_history"]["choices"] == ("current", "trail", "all")
    every = set(options) | set(comparison) | set(animation)
    # `compare_stimulus` and `layout` are named parameters of `compare_scanpaths`.
    enumerated = {
        f.name for f in figure_fields.FIELDS if isinstance(f, figure_fields.Choice)
    }
    assert enumerated - {"compare_stimulus", "layout"} <= every


@pytest.mark.parametrize(
    ("spelling", "name"),
    [
        ("print", "Print / grayscale"),
        ("grayscale", "Print / grayscale"),
        ("high-contrast", "High contrast"),
        ("High contrast", "High contrast"),
        ("default", "Default (colorblind-safe)"),
    ],
)
def test_palettes_take_their_short_names(spelling, name):
    assert plots.normalize_palette(spelling) == name


def test_an_unknown_palette_lists_the_short_names():
    with pytest.raises(ValueError, match="choose one of default, print, high-contrast"):
        plots.normalize_palette("sepia")


@pytest.mark.parametrize("kind", ["static", "animation", "comparison"])
def test_figure_options_describes_each_option_as_the_registry_does(kind):
    defaults = sps.figure_options(kind)
    for name, option in sps.figure_options(kind, choices=True).items():
        assert option["default"] == defaults[name]
        assert option["description"], name
        assert "(default:" not in option["description"], name
        field = figure_fields.BY_NAME.get(name)
        match field:
            case None:  # the second scanpath's tables
                assert option["type"] == "table"
            case figure_fields.Number(bounds=bounds, integer=integer):
                assert option["type"] == ("integer" if integer else "number")
                assert option["bounds"] == bounds
            case figure_fields.Choice(values=values):
                assert (option["type"], option["choices"]) == ("choice", values)
            case _:
                # The names figure_options' docstring documents.
                documented = {
                    figure_fields.Switch: "switch",
                    figure_fields.Color: "color",
                    figure_fields.Column: "column",
                    figure_fields.Text: "text",
                    figure_fields.Pair: "pair",
                    figure_fields.Many: "names",
                    figure_fields.Composite: "mapping",
                    figure_fields.Context: "context",
                }
                assert option["type"] == documented[type(field)]
                assert option["bounds"] is None


def test_an_option_is_described_by_the_flag_that_changes_its_default():
    options = sps.figure_options(choices=True)
    # Off by default: described by the flag that turns it on.
    assert options["show_heatmap"]["default"] is False
    assert "--show-heatmap" in options["show_heatmap"]["flags"]
    assert options["show_heatmap"]["description"] == "Draw the heatmap."
    # No flag sets it: its registry entry's own words.
    assert options["connector_y"]["flags"] == ()
    assert options["connector_y"]["description"] == figure_fields.help_text(
        "connector_y"
    )


def test_every_kind_of_field_has_a_type_name():
    kinds = {type(field) for field in figure_fields.FIELDS}
    assert kinds <= set(figure_fields._VALUE_TYPES)
