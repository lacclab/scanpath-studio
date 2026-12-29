"""`render` has a flag for every figure option.

The reproduce-in-code block names, rather than drops, any setting the CLI
cannot say (`ReproductionCode.cli_unsupported`). Every figure option — fixation
opacity, the text and background colours, colour-bar styling, raw gaze (input
and style), *Show full monitor*, the x/y fields, line spacing, Compare's
per-scanpath styles and legend, … — has a flag and an emitter, so the printed
command draws the figure.

Three things are pinned here:

* **the guard** — a settings dict with *every* figure option off its default
  leaves `cli_unsupported` empty, and the table of those values must cover every
  option `api.figure_options` lists, so a future option without a flag fails
  here by name rather than quietly being named in the app;
* **each flag reaches the builder** under the keyword it stands for;
* **the round trip**: render with `--print-code cli`, run the
  printed command, and the two figures' JSON is identical.
"""

from __future__ import annotations

import shlex

import pytest

from scanpath_studio import api, cli
from scanpath_studio.figures import code_snippet as cs
from scanpath_studio.figures.compared_readings import ComparedReading
from scanpath_studio.figures.figure_fields import drawn_in
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.figure_style import SACCADE_CLASS_COLORS

#: A 1x1 PNG, for the stimulus-image flags.
_PNG_1x1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d49444154789c6360000002000100052301e20000000049454e44ae"
    "426082"
)

#: Two recorded readings of the same paragraph.
TRIAL = ("l37_273", "l37_273_2_2_2_Adv")
OTHER = ("l7_183", "l7_183_2_2_2_Adv")

#: Every figure option at a value that is *not* its default. The guard below
#: asserts this covers `api.figure_options(kind)` for every kind, so adding an
#: option means adding it here — and then giving it a `render` flag.
NON_DEFAULT = {
    "show_word_boxes": True,
    "show_text": False,
    "show_fixations": False,
    "show_fixation_index": True,
    "show_saccades": False,
    "show_heatmap": True,
    "show_saccade_arrows": True,
    "show_raw_gaze": True,
    "heatmap_style": "Smoothed",
    "heatmap_norm": "Log",
    "heatmap_metric": None,  # "counts" at the figure level
    "heatmap_sigma_px": 15.0,
    "heatmap_colorscale": "Greens",
    "heatmap_color_range": (0.0, 900.0),
    "heatmap_column": "gpt2_surprisal",
    "heatmap_title": "Surprisal",
    "x_field": "order_in_trial",
    "y_field": "duration_ms",
    "reverse_x_axis": True,
    "reverse_y_axis": True,
    "x_axis_title": "",
    "x_tick_step": 2.0,
    "x_tick_suffix": " th",
    "chart_x_range": (0.0, 40.0),
    "y_axis_title": "Duration",
    "y_axis_title_position": "above",
    "y_tick_step": 100.0,
    "y_tick_suffix": " ms",
    "chart_y_range": (0.0, 900.0),
    "color_by": "duration_ms",
    "color_by_line": True,
    "fixation_color": "#aa0000",
    "fixation_colorscale": "Viridis",
    "fixation_color_range": (100.0, 400.0),
    "fixation_symbol": "square",
    "font_color": "#111111",
    "fixation_opacity": 0.5,
    "hollow_fixations": True,
    "redact_text": True,
    "marker_size_range": (5, 20),
    "marker_size_scale": "log",
    "marker_duration_range": (80.0, 900.0),
    "show_duration_size_legend": True,
    "legend_layout": {
        "saccades": {
            "position": "right-outside",
            "arrangement": "stacked",
            "size": 14,
        },
        "size_key": {"position": "top-left-inside"},
    },
    "fixation_snap_to_line": True,
    "fixation_snap_position": 0.25,
    "fixation_flags": {"short": {"mode": "Hide", "threshold_ms": 90.0}},
    # The co-animation's B flags (`--compare-fixation-flag`).
    "fixation_flags_b": {"long": {"mode": "Highlight", "threshold_ms": 700.0}},
    "fixation_hover_fields": ["duration_ms"],
    "word_hover_fields": ["text"],
    "word_hover_measure": "first_fixation_duration_ms",
    "fixation_index_font_size": 14,
    "fixation_index_font_color": "#222222",
    "fixation_index_position": "inside",
    "saccade_color": "#123456",
    "saccade_style": "dash",
    "saccade_width": 3.0,
    "saccade_opacity": 0.5,
    # The finer design choices (sizes, outlines, frame, fonts, fills).
    "saccade_arrow_size": 18.0,
    "saccade_arrow_position": "End",
    "heatmap_opacity": 0.8,
    "fixation_outline_width": 1.5,
    "fixation_outline_color": "#336699",
    "show_plot_frame": False,
    "plot_frame_color": "#999999",
    "coordinate_grid_font_size": 12,
    "title_font_size": 28,
    "caption_font_size": 16,
    "caption_color": "#222222",
    "show_credit": True,
    "fixation_colorbar_thickness": 20,
    "fixation_colorbar_length": 0.5,
    "heatmap_colorbar_thickness": 24,
    "heatmap_colorbar_length": 0.75,
    "saccade_color_mode": "By type",
    "saccade_type_colors": {**SACCADE_CLASS_COLORS, "regression": "#abcdef"},
    "show_saccade_type_legend": False,
    "show_color_legend": False,
    "show_highlight_legend": False,
    "saccade_types": ["forward", "regression"],
    "saccade_render_mode": "Arc",
    "saccade_source": "Recorded",
    "highlight_style": "Mark border",
    "highlight_column": "is_in_aspan",
    "highlight_tags": ("Target",),
    "text_color": "#333333",
    "highlight_text_color": "#444444",
    "highlight_border_color": "#555555",
    "selected_fixations": ("2", "3"),
    "selected_fixation_symbol": "square-open",
    "selected_fixation_color": "#009e73",
    "selected_words": ("4",),
    "selected_word_style": "Underline",
    "selected_word_color": "#009e73",
    "background_color": "#fafafa",
    "fit_to_monitor": False,
    "crop_margin": 30.0,
    "show_coordinate_grid": True,
    "coordinate_grid_spacing": 250.0,
    "line_spacing": 2.5,
    "scale_text_to_boxes": False,
    "show_fixation_colorbar": False,
    "fixation_colorbar_orientation": "Horizontal",
    "fixation_colorbar_tickangle": 30,
    "fixation_colorbar_tickfont_size": 14,
    "show_heatmap_colorbar": False,
    "heatmap_colorbar_orientation": "Horizontal",
    "heatmap_colorbar_tickangle": -30,
    "heatmap_colorbar_tickfont_size": 10,
    "stimulus_image": "page.png",
    "stimulus_image_size": (1200, 800),
    "stimulus_image_origin": (10.0, 20.0),
    "stimulus_image_opacity": 0.5,
    "show_stimulus_image": True,
    "raw_gaze_color_mode": "One color",
    "raw_gaze_color": "#666666",
    "raw_gaze_marker_size": 3.0,
    "raw_gaze_opacity": 0.4,
    "show_raw_gaze_colorbar": False,
    "raw_gaze_colorbar_orientation": "Horizontal",
    "raw_gaze_colorbar_tickangle": 45,
    "raw_gaze_colorbar_tickfont_size": 11,
    "raw_gaze_colorbar_thickness": 18,
    "raw_gaze_colorbar_length": 0.6,
    "word_box_color": "#777777",
    "word_box_fill_color": "#888888",
    "word_box_fill_opacity": 0.3,
    "word_box_line_opacity": 0.4,
    "show_raw_gaze_legend": True,
    "illustration_text": "Schematic",
    # The replay's own.
    "gaze_history": "trail",
    "gaze_trail_ms": 450,
    "gaze_hold": True,
    "gaze_fade": True,
    "highlight_current_word": True,
    "anim_grid_step_ms": 50.0,
    "anim_max_frames": 200,
    "grow_fixations": True,
    "fade_fixations": True,
    "grow_start": 0.4,
    "fade_opacity": 0.5,
    "x_range": (100.0, 900.0),
    "y_range": (50.0, 600.0),
    "trail_fixations": True,
    "trail_length": 1,
    "gaze_spotlight": True,
    "spotlight_size": 0.3,
    "spotlight_shade": 0.5,
    "estimate_onsets": True,
    "fixation_gap_ms": 30,
    # The comparison's (and the co-animation's).
    "show_legend": False,  # on by default
    "compare_stimulus": "b",
    "label_a": "A",
    "label_b": "B",
    "style_a": {"fixation_color": "#aa0000", "fixation_opacity": 0.5},
    "style_b": {
        "saccade_style": "dot",
        "hollow_fixations": True,
        "word_box_line_opacity": 0.25,
        "word_box_fill_opacity": 0,
    },
    "stimulus_image_b": "page_b.png",
    "stimulus_image_size_b": (1000, 700),
    "stimulus_image_origin_b": (5.0, 6.0),
}

#: What no settings dict can make a flag out of: the derived keywords the app
#: fills in itself (the drift connectors, the resolved disclosure), and B's
#: *frames*, which are data rather than options.
_NOT_OPTIONS = (cs._DERIVED_SETTINGS - {"show_raw_gaze"}) | {"words_b", "fixations_b"}

DEMO = cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Bundled demo")


def _maximal_state(kind: str) -> cs.ViewRequest:
    options = api.figure_options(kind)
    return cs.ViewRequest(
        mode=Mode.from_builder(kind, second_reading=True),
        settings={
            **options,
            **{key: value for key, value in NON_DEFAULT.items() if key in options},
        },
        participant=TRIAL[0],
        trial=TRIAL[1],
        # A comparison needs its B; so does the co-animation, whose B-side
        # options `render` refuses without `--compare-participant`.
        compare=(
            cs.Comparison(b=ComparedReading(participant=OTHER[0], trial=OTHER[1]))
            if kind in ("comparison", "animation")
            else None
        ),
    )


# ---------------------------------------------------------------------------
# The guard
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("kind", cs.KINDS)
def test_the_table_names_every_figure_option(kind):
    """The guard is only as good as its table: an option missing here is one the
    next test cannot see, so it fails first, by name."""
    missing = set(api.figure_options(kind)) - _NOT_OPTIONS - set(NON_DEFAULT)
    assert not missing, (
        f"figure options with no non-default value in NON_DEFAULT: {sorted(missing)}"
        " — add one, then give the option a `render` flag and an emitter in "
        "code_snippet._CLI_EMITTERS."
    )


@pytest.mark.parametrize("kind", cs.KINDS)
def test_every_non_default_option_has_a_render_flag(kind):
    """With every option changed, nothing is left for the CLI form to name
    instead of saying."""
    state = _maximal_state(kind)
    defaults = api.figure_options(kind)
    unchanged = [
        key
        for key in set(defaults) - _NOT_OPTIONS
        if cs._comparable(state.settings[key]) == cs._comparable(defaults[key])
    ]
    assert not unchanged, f"NON_DEFAULT restates a default: {unchanged}"

    command, unsupported = cs.cli_snippet(DEMO, state)
    assert unsupported == [], f"`render` has no flag for: {unsupported}"
    # …and every flag written is one the parser takes, with a value it accepts.
    argv = shlex.split(command.replace(" \\\n", " "))
    assert argv[:2] == ["scanpath-studio", "render"]
    cli._render_parser().parse_args(argv[2:])


def test_a_palette_is_named_only_when_the_figure_wears_it():
    """Every colour has a flag, so a palette is named only when it saves
    flags — and only when each colour it writes that the figure draws is the
    figure's."""
    settings = {**api.figure_options("static"), "text_color": "#333333"}
    # *Print / grayscale*'s text colour, and nothing else of it: naming it would
    # turn the fixations, saccades and colour scales grey.
    command, _ = cs.cli_snippet(
        DEMO, cs.ViewRequest(mode=Mode.STATIC, settings=settings)
    )
    assert "--palette" not in command
    assert "--text-color '#333333'" in command

    from scanpath_studio.figures.figure_style import palette_settings

    greyscale = palette_settings("Print / grayscale")
    settings = {
        **api.figure_options("static"),
        **{k: v for k, v in greyscale.items() if k != "word_label_color"},
        "text_color": greyscale["word_label_color"],
        # One colour moved back to its default after the palette was applied.
        "fixation_color": api.figure_options("static")["fixation_color"],
    }
    command, _ = cs.cli_snippet(
        DEMO, cs.ViewRequest(mode=Mode.STATIC, settings=settings)
    )
    # A palette one of whose colours the figure does not wear is not named —
    # its colours are spelt out instead.
    assert "--palette" not in command
    assert "--text-color" in command
    settings["fixation_color"] = greyscale["fixation_color"]
    command, _ = cs.cli_snippet(
        DEMO, cs.ViewRequest(mode=Mode.STATIC, settings=settings)
    )
    assert "--palette print" in command
    assert "--fixation-color" not in command and "--text-color" not in command


# ---------------------------------------------------------------------------
# Each flag reaches the builder
# ---------------------------------------------------------------------------
def _spy(monkeypatch, name: str) -> dict:
    seen: dict = {}
    real = getattr(api, name)

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(api, name, spy)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **kwargs: path)
    return seen


_BASE = ["render", "--sample", "-p", TRIAL[0], "-t", TRIAL[1], "-o", "unused.html"]
_COMPARE = ["--compare-participant", OTHER[0], "--compare-trial", OTHER[1]]


@pytest.mark.parametrize(
    ("flags", "kwarg", "expected"),
    [
        (["--fixation-opacity", "0.5"], "fixation_opacity", 0.5),
        (["--marker-size-scale", "linear"], "marker_size_scale", "linear"),
        (
            ["--marker-duration-range", "80", "900"],
            "marker_duration_range",
            (80.0, 900.0),
        ),
        (["--show-duration-size-legend"], "show_duration_size_legend", True),
        (["--no-show-duration-size-legend"], "show_duration_size_legend", False),
        (["--no-color-legend"], "show_color_legend", False),
        (["--no-highlight-legend"], "show_highlight_legend", False),
        (
            [
                "--legend",
                "saccades=right-outside,14,stacked",
                "--legend",
                "size-key=bottom-center-outside",
            ],
            "legend_layout",
            {
                "saccades": {
                    "position": "right-outside",
                    "arrangement": "stacked",
                    "size": 14,
                },
                "size_key": {"position": "bottom-center-outside"},
            },
        ),
        (["--hollow-fixations"], "hollow_fixations", True),
        (["--redact-text"], "redact_text", True),
        (["--color-by-line"], "color_by_line", True),
        (["--fixation-color-range", "100", "400"], "fixation_color_range", (100, 400)),
        (["--heatmap-color-range", "0", "900"], "heatmap_color_range", (0.0, 900.0)),
        (["--fixation-index-font-size", "14"], "fixation_index_font_size", 14),
        (
            ["--fixation-index-font-color", "#222222"],
            "fixation_index_font_color",
            "#222222",
        ),
        (["--fixation-index-position", "below"], "fixation_index_position", "below"),
        (["--text-color", "#333333"], "text_color", "#333333"),
        (["--highlight-text-color", "#444444"], "highlight_text_color", "#444444"),
        (["--highlight-border-color", "#555555"], "highlight_border_color", "#555555"),
        (["--selected-fixations", "2,3"], "selected_fixations", ["2", "3"]),
        (["--selected-words", '["4", "5"]'], "selected_words", ["4", "5"]),
        (["--highlight-tags", "Target,Review"], "highlight_tags", ["Target", "Review"]),
        (["--selected-word-style", "mark-text"], "selected_word_style", "Mark text"),
        (["--background-color", "#fafafa"], "background_color", "#fafafa"),
        (["--line-spacing", "2.5"], "line_spacing", 2.5),
        (["--no-scale-text-to-boxes"], "scale_text_to_boxes", False),
        (
            ["--word-hover-measure", "first_fixation_duration_ms"],
            "word_hover_measure",
            "first_fixation_duration_ms",
        ),
        (["--x-field", "order_in_trial"], "x_field", "order_in_trial"),
        (["--y-field", "duration_ms"], "y_field", "duration_ms"),
        (["--reverse-x"], "reverse_x_axis", True),
        (["--reverse-y"], "reverse_y_axis", True),
        (["--no-full-monitor"], "fit_to_monitor", False),
        (["--crop-margin", "30"], "crop_margin", 30.0),
        (["--no-fixation-colorbar"], "show_fixation_colorbar", False),
        (
            ["--fixation-colorbar-orientation", "horizontal"],
            "fixation_colorbar_orientation",
            "Horizontal",
        ),
        (["--fixation-colorbar-tickangle", "-30"], "fixation_colorbar_tickangle", -30),
        (
            ["--fixation-colorbar-tickfont-size", "14"],
            "fixation_colorbar_tickfont_size",
            14,
        ),
        (["--no-heatmap-colorbar"], "show_heatmap_colorbar", False),
        (
            ["--heatmap-colorbar-orientation", "horizontal"],
            "heatmap_colorbar_orientation",
            "Horizontal",
        ),
        (["--heatmap-colorbar-tickangle", "-30"], "heatmap_colorbar_tickangle", -30),
        (
            ["--heatmap-colorbar-tickfont-size", "14"],
            "heatmap_colorbar_tickfont_size",
            14,
        ),
        (["--no-raw-gaze-colorbar"], "show_raw_gaze_colorbar", False),
        (
            ["--raw-gaze-colorbar-orientation", "horizontal"],
            "raw_gaze_colorbar_orientation",
            "Horizontal",
        ),
        (["--raw-gaze-colorbar-tickangle", "-30"], "raw_gaze_colorbar_tickangle", -30),
        (
            ["--raw-gaze-colorbar-tickfont-size", "14"],
            "raw_gaze_colorbar_tickfont_size",
            14,
        ),
        (
            ["--raw-gaze-color-mode", "one-color"],
            "raw_gaze_color_mode",
            "One color",
        ),
        (["--raw-gaze-color", "#666666"], "raw_gaze_color", "#666666"),
        (["--raw-gaze-marker-size", "3"], "raw_gaze_marker_size", 3.0),
        (["--raw-gaze-opacity", "0.4"], "raw_gaze_opacity", 0.4),
        (["--word-box-color", "#777777"], "word_box_color", "#777777"),
        (["--word-box-fill-color", "#888888"], "word_box_fill_color", "#888888"),
        (["--word-box-fill-opacity", "0.3"], "word_box_fill_opacity", 0.3),
        (["--word-box-line-opacity", "0.4"], "word_box_line_opacity", 0.4),
        (
            ["--heatmap-column", "gpt2_surprisal"],
            "heatmap_column",
            "gpt2_surprisal",
        ),
        (["--heatmap-title", "Surprisal"], "heatmap_title", "Surprisal"),
        (["--show-stimulus-image"], "show_stimulus_image", True),
    ],
)
def test_each_static_flag_reaches_its_keyword(monkeypatch, flags, kwarg, expected):
    seen = _spy(monkeypatch, "plot_scanpath")
    cli.main([*_BASE, *flags])
    assert cs._comparable(seen[kwarg]) == cs._comparable(expected)


_BUILDER_FOR_KIND = {
    "static": "plot_scanpath",
    "animation": "animate_scanpath",
    "comparison": "compare_scanpaths",
}
#: A value the command writes and the builder receives in another spelling of
#: the same meaning.
_SAME_MEANING = {"heatmap_metric": (None, "counts")}


#: The same options with every layer the maximal table switches off back on, so
#: the styling those layers take is written and checked too.
_LAYERS_ON = {
    "show_fixations": True,
    "show_saccades": True,
    "show_plot_frame": True,
    "highlight_style": "Mark text",
}


def _command_reaches_builder(kind, settings, monkeypatch) -> tuple[set, list]:
    """Run the Share → Code command for `settings`; return the options it wrote
    and those that reached the builder changed."""
    state = _maximal_state(kind)
    state.settings.update(settings)
    command, _ = cs.cli_snippet(DEMO, state)
    argv = shlex.split(command.replace(" \\\n", " "))[1:]
    if "-o" in argv:
        index = argv.index("-o")
        del argv[index : index + 2]
    seen = _spy(monkeypatch, _BUILDER_FOR_KIND[kind])
    cli.main([*argv, "-o", "out.html"])

    def written(flags: list[str]) -> bool:
        n = len(flags)
        return n > 0 and any(argv[i : i + n] == flags for i in range(len(argv)))

    checked, wrong = set(), []
    for key, value in state.settings.items():
        emit = cs._CLI_EMITTERS.get(key)
        if emit is None or not written(emit(value)):
            continue
        checked.add(key)
        got = seen.get(key, "<not passed>")
        if _SAME_MEANING.get(key) == (value, got):
            continue
        if cs._comparable(got) != cs._comparable(value):
            wrong.append(f"{key}: wrote {value!r}, builder got {got!r}")
    return checked, wrong


#: Options no command for that figure writes as their own flags, each with why;
#: every other option the builder takes must be written and checked.
_NOT_WRITTEN_ALONE = {
    "saccade_type_colors": "merged into --saccade-type-color pairs, checked in "
    "test_each_static_flag_reaches_its_keyword",
    "style_b": "a single replay writes a reduced --style-b spec",
    "highlight_tags": "written only beside a highlight of the tagged words, which "
    "test_the_command_highlights_the_chosen_tags checks",
}


@pytest.mark.parametrize("kind", cs.KINDS)
def test_every_option_the_command_writes_reaches_the_builder(
    kind, monkeypatch, tmp_path
):
    """Run the 🔗 Share → Code command for every option changed, and check each
    option it writes arrives at the builder with its value.

    Parsing the command (above) proves each flag exists; a flag also has to be
    handed on (`cli._field_flag_values`, `_DIRECT_OPTION_FLAGS`,
    or its own code), or `render` accepts it and draws
    the default. A layer that is off
    takes no styling, so the command runs twice: as the maximal table has it,
    and with those layers on. Between them every option with an emitter must be
    checked, or the coverage silently shrinks."""
    monkeypatch.chdir(tmp_path)
    for name in ("page.png", "page_b.png"):
        (tmp_path / name).write_bytes(_PNG_1x1)
    # `render` refuses a replay with both fixations and saccades off, so a
    # replay draws one in each pass: fixations first, then saccades.
    replay = kind == "animation"
    first = {"show_fixations": True} if replay else {}
    layered = {**_LAYERS_ON, "show_fixations": False} if replay else _LAYERS_ON
    checked, wrong = _command_reaches_builder(kind, first, monkeypatch)
    more, more_wrong = _command_reaches_builder(kind, layered, monkeypatch)
    assert not wrong + more_wrong, wrong + more_wrong
    # What this figure draws with: a replay command here carries two scanpaths.
    view = {"static": "static", "comparison": "comparison"}.get(kind, "co_replay")
    expected = drawn_in(api.figure_options(kind), view) & set(cs._CLI_EMITTERS)
    unchecked = expected - checked - more - set(_NOT_WRITTEN_ALONE)
    assert not unchecked, (
        f"never written by the command, so never checked: {sorted(unchecked)}"
    )


def test_a_bare_render_passes_none_of_them(monkeypatch):
    """A flag left off must leave the builder its own default — the switches
    in particular are passed only when flipped."""
    seen = _spy(monkeypatch, "plot_scanpath")
    cli.main(_BASE)
    new = {"word_hover_measure", *cs.FIELD_FLAGS}
    assert not new & set(seen), sorted(new & set(seen))
    assert seen["raw_gaze"] is None


def test_the_sample_raw_gaze_reaches_the_builder(monkeypatch):
    seen = _spy(monkeypatch, "plot_scanpath")
    cli.main([*_BASE, "--sample-raw-gaze"])
    frame = seen["raw_gaze"]
    assert {TRIAL[1], OTHER[1]} <= set(frame["trial_id"])


def test_a_raw_gaze_file_reaches_the_builder(monkeypatch, tmp_path):
    path = tmp_path / "gaze.csv"
    samples = api.load_sample_raw_gaze(names="canonical").head(100)
    samples.to_csv(path, index=False)
    seen = _spy(monkeypatch, "plot_scanpath")
    cli.main([*_BASE, "--raw-gaze", str(path)])
    assert len(seen["raw_gaze"]) == len(samples)


def test_a_raw_gaze_mapping_names_the_columns(monkeypatch, tmp_path):
    """`--raw-gaze-schema` is `--fixation-schema`'s twin: a table whose columns
    auto-detection can't read is mapped by hand."""
    path = tmp_path / "gaze.csv"
    frame = (
        api.load_sample_raw_gaze(names="canonical")
        .head(100)
        .rename(columns={"x": "GX", "y": "GY", "trial_id": "TRIAL"})
    )
    frame.drop(columns=["unique_trial_id", "text_id"]).to_csv(path, index=False)
    with pytest.raises(SystemExit, match="--raw-gaze-schema"):
        cli.main([*_BASE, "--raw-gaze", str(path)])
    seen = _spy(monkeypatch, "plot_scanpath")
    schema = (
        '{"participant": "participant_id", "trial": "TRIAL", "x": "GX", "y": "GY", '
        '"timestamp": "timestamp_ms"}'
    )
    cli.main([*_BASE, "--raw-gaze", str(path), "--raw-gaze-schema", schema])
    assert len(seen["raw_gaze"]) == len(frame)


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--sample-raw-gaze", "--raw-gaze", "x.csv"], "not both"),
        (["--raw-gaze-schema", "{}"], "pass --raw-gaze too"),
        (["--compare-legend"], "--compare-participant"),
        (["--style-a", "fixation_opacity=0.5"], "--compare-participant"),
        (["--stimulus-image-b", "b.png"], "--compare-participant"),
    ],
)
def test_a_flag_without_what_it_describes_is_refused(argv, expected):
    with pytest.raises(SystemExit, match=expected):
        cli.main([*_BASE, *argv])


def test_the_sample_raw_gaze_needs_the_sample(tmp_path):
    with pytest.raises(SystemExit, match="needs --sample"):
        cli.main(
            [
                "render",
                "--words",
                "w.csv",
                "--sample-raw-gaze",
                "-o",
                str(tmp_path / "x.html"),
            ]
        )


def test_the_comparison_flags_reach_compare_scanpaths(monkeypatch, tmp_path):
    image = tmp_path / "b.png"
    image.write_bytes(_PNG_1x1)
    seen = _spy(monkeypatch, "compare_scanpaths")
    cli.main(
        [
            *_BASE,
            *_COMPARE,
            "--compare-layout",
            "side-by-side",
            "--compare-legend",
            "--style-a",
            "fixation_color=#aa0000,saccade_style=dashdot",
            "--style-a",
            "fixation_opacity=0.5,marker_size_range=6:18,hollow_fixations=true",
            "--style-b",
            "saccade_color=#00aa00,saccade_width=2.5,word_box_line_opacity=0.25",
            "--style-b",
            "word_box_fill_opacity=0",
            "--stimulus-image-b",
            str(image),
            "--stimulus-image-size-b",
            "800x600",
            "--stimulus-image-origin-b",
            "10,20",
        ]
    )
    assert seen["show_legend"] is True
    assert seen["style_a"] == {
        "fixation_color": "#aa0000",
        "saccade_style": "dashdot",
        "fixation_opacity": 0.5,
        "marker_size_range": (6, 18),
        "hollow_fixations": True,
    }
    assert seen["style_b"] == {
        "saccade_color": "#00aa00",
        "saccade_width": 2.5,
        "word_box_line_opacity": 0.25,
        "word_box_fill_opacity": 0.0,
    }
    assert seen["stimulus_image_b"] == str(image)
    assert seen["stimulus_image_size_b"] == (800, 600)
    assert seen["stimulus_image_origin_b"] == (10.0, 20.0)


@pytest.mark.parametrize(
    "spec",
    [
        "fixation_color=red",  # colours are #RRGGBB only
        "saccade_style=wavy",
        "marker_size_range=6",
        "hollow_fixations=maybe",
        "fixation_opacity",
        "bogus=1",
    ],
)
def test_a_bad_style_spec_is_a_message(spec):
    with pytest.raises(SystemExit, match="--style-a: can't read"):
        cli.main([*_BASE, *_COMPARE, "--style-a", spec])


def test_the_co_animation_flags_reach_animate_scanpath(monkeypatch):
    seen = _spy(monkeypatch, "animate_scanpath")
    cli.main(
        [
            *_BASE,
            *_COMPARE,
            "--animate",
            "--compare-legend",
            "--compare-stimulus",
            "b",
            "--fixation-opacity",
            "0.5",
        ]
    )
    assert seen["show_legend"] is True
    assert seen["compare_stimulus"] == "b"
    assert seen["fixation_opacity"] == 0.5
    assert seen["trial_b"] == OTHER


# ---------------------------------------------------------------------------
# The round trip — the printed command draws the same figure
# ---------------------------------------------------------------------------
def _figures(monkeypatch, argv_list) -> list:
    figures: list = []

    def capture(fig, path, **_kwargs):
        figures.append(fig)
        return path

    monkeypatch.setattr(api, "save_figure", capture)
    for argv in argv_list:
        cli.main(argv)
    return figures


def _round_trip(monkeypatch, capsys, flags: list[str]):
    """Render ``flags`` with `--print-code cli`, then run what it printed."""
    original = [*_BASE[:-2], *flags, "--print-code", "cli", "-o", "a.html"]
    capsys.readouterr()
    (first,) = _figures(monkeypatch, [original])
    printed = capsys.readouterr().out.strip()
    assert "No `render` flag" not in printed, printed
    replay = shlex.split(printed.replace(" \\\n", " "))
    assert replay[:2] == ["scanpath-studio", "render"]
    (second,) = _figures(monkeypatch, [replay[1:]])
    return first, second, printed


#: Single-trial options, all at once, on the demo trial the raw gaze covers.
STATIC_FLAGS = [
    # The layers the styling below applies to (a layer that is off takes no
    # styling flags).
    "--word-boxes",
    "--heatmap",
    "--fixation-index",
    "--sample-raw-gaze",
    "--raw-gaze-color",
    "#666666",
    "--raw-gaze-marker-size",
    "3",
    "--raw-gaze-opacity",
    "0.4",
    "--word-box-color",
    "#777777",
    "--word-box-fill-color",
    "#888888",
    "--word-box-fill-opacity",
    "0.3",
    "--word-box-line-opacity",
    "0.4",
    "--fixation-opacity",
    "0.5",
    "--hollow-fixations",
    "--color-by",
    "duration_ms",
    "--fixation-color-range",
    "100",
    "400",
    "--heatmap-color-range",
    "0",
    "900",
    "--fixation-index-font-size",
    "14",
    "--fixation-index-font-color",
    "#222222",
    "--text-color",
    "#333333",
    "--redact-text",
    "--highlight-text-color",
    "#444444",
    "--highlight-style",
    "mark-border",
    "--highlight-border-color",
    "#555555",
    "--background-color",
    "#fafafa",
    "--line-spacing",
    "2.5",
    "--no-scale-text-to-boxes",
    "--word-hover-measure",
    "first_fixation_duration_ms",
    "--no-full-monitor",
    "--no-fixation-colorbar",
    "--fixation-colorbar-orientation",
    "horizontal",
    "--fixation-colorbar-tickangle",
    "30",
    "--fixation-colorbar-tickfont-size",
    "14",
    "--no-heatmap-colorbar",
    "--heatmap-colorbar-orientation",
    "horizontal",
    "--heatmap-colorbar-tickangle",
    "30",
    "--heatmap-colorbar-tickfont-size",
    "14",
    "--no-raw-gaze-colorbar",
    "--raw-gaze-colorbar-orientation",
    "horizontal",
    "--saccade-color-by-direction",
    "--saccade-type-color",
    "regression=#abcdef",
]


def test_every_new_static_option_round_trips(monkeypatch, capsys):
    first, second, printed = _round_trip(monkeypatch, capsys, STATIC_FLAGS)
    for flag in (
        "--sample-raw-gaze",
        "--no-fit-to-monitor",
        "--no-show-fixation-colorbar",
        "--no-show-heatmap-colorbar",
        "--no-show-raw-gaze-colorbar",
    ):
        assert flag in printed
    assert "Raw gaze" in {trace.name for trace in first.data}
    assert first.to_json() == second.to_json()


def test_the_color_by_line_and_axis_fields_round_trip(monkeypatch, capsys):
    """Kept apart from the rest: a non-spatial axis turns the scanpath into a
    chart, which would hide what the other options do."""
    first, second, _ = _round_trip(monkeypatch, capsys, ["--color-by-line"])
    assert first.to_json() == second.to_json()
    first, second, printed = _round_trip(
        monkeypatch,
        capsys,
        ["--x-field", "order_in_trial", "--y-field", "duration_ms"],
    )
    assert "--x-field order_in_trial" in printed
    assert first.to_json() == second.to_json()


def test_every_new_comparison_option_round_trips(monkeypatch, capsys, tmp_path):
    image = tmp_path / "b.png"
    image.write_bytes(_PNG_1x1)
    first, second, printed = _round_trip(
        monkeypatch,
        capsys,
        [
            *_COMPARE,
            "--compare-layout",
            "side-by-side",
            "--compare-legend",
            "--style-a",
            "fixation_color=#aa0000,saccade_style=dashdot,fixation_opacity=0.5",
            "--style-b",
            "saccade_color=#00aa00,marker_size_range=6:18,hollow_fixations=true",
            "--stimulus-image-b",
            str(image),
            "--stimulus-image-size-b",
            "800x600",
            "--stimulus-image-origin-b",
            "10,20",
            "--fixation-opacity",
            "0.6",
            "--background-color",
            "#fafafa",
        ],
    )
    assert "--style-a" in printed and "--stimulus-image-b" in printed
    assert first.to_json() == second.to_json()


def test_the_co_animation_round_trips(monkeypatch, capsys):
    """`--compare-participant` is written for the two-reading replay too: the
    labels, the stimulus and the legend are refused without it."""
    first, second, printed = _round_trip(
        monkeypatch,
        capsys,
        [
            *_COMPARE,
            "--animate",
            "--compare-stimulus",
            "b",
            "--compare-legend",
            "--label-a",
            "Reader A",
            "--label-b",
            "Reader B",
            "--no-fixations",
        ],
    )
    assert f"--compare-participant {OTHER[0]}" in printed
    assert f"--compare-trial {OTHER[1]}" in printed
    assert "--label-a 'Reader A'" in printed
    assert "--no-show-fixations" in printed
    assert [(t.name, t.mode) for t in first.data if t.showlegend] == [
        ("Reader A", "lines"),
        ("Reader B", "lines"),
    ]
    assert first.to_json() == second.to_json()


@pytest.mark.parametrize("replay", [False, True], ids=["compare", "co-animation"])
def test_b_fixation_window_round_trips(monkeypatch, capsys, replay):
    """B's window is a builder parameter, so the printed recipe names it, in
    both languages."""
    mode = ["--animate", "--anim-max-frames", "8"] if replay else []
    flags = [*_COMPARE, *mode, "--compare-fixation-index-range", "5:30"]
    original, from_cli, command = _round_trip(monkeypatch, capsys, flags)
    assert "--fixation-index-range-b 5:30" in command
    assert original.to_json() == from_cli.to_json()
    (whole,) = _figures(monkeypatch, [[*_BASE[:-2], *_COMPARE, *mode, "-o", "a.html"]])
    assert whole.to_json() != original.to_json()

    _figures(
        monkeypatch, [[*_BASE[:-2], *flags, "--print-code", "python", "-o", "a.html"]]
    )
    python = capsys.readouterr().out
    assert "fixation_index_range_b=(5, 30)" in python
    namespace = {}
    exec(compile(python, "<snippet>", "exec"), namespace)  # noqa: S102
    assert namespace["fig"].to_json() == original.to_json()


@pytest.mark.parametrize("replay", [False, True], ids=["compare", "co-animation"])
def test_compact_code_keeps_the_drawn_styles_in_both_languages(
    monkeypatch, capsys, replay
):
    flags = [
        *_COMPARE,
        "--fixation-index",
        "--fixation-index-font-color",
        "#654321",
        "--marker-size-range",
        "12",
        "31",
        "--saccade-width",
        "8",
        "--style-a",
        "fixation_color=#aa0000,saccade_width=3",
        "--style-b",
        "fixation_color=#00aa00,marker_size_range=6:18,word_box_color=#ff8800",
    ]
    if replay:
        flags += ["--animate", "--anim-max-frames", "8"]
    original, from_cli, command = _round_trip(monkeypatch, capsys, flags)
    assert (
        "--fixation-index-font-color" not in command
        and "--saccade-width" not in command
    )
    assert "fixation_color=#aa0000" in command and "--marker-size-range" in command
    assert ("word_box_color=#ff8800" in command) == (not replay)

    _figures(
        monkeypatch, [[*_BASE[:-2], *flags, "--print-code", "python", "-o", "a.html"]]
    )
    python = capsys.readouterr().out
    assert (
        "fixation_index_font_color=" not in python
        and "\n    saccade_width=" not in python
    )
    assert "'fixation_color': '#00aa00'" in python
    namespace = {}
    exec(compile(python, "<compact snippet>", "exec"), namespace)  # noqa: S102
    assert namespace["fig"].to_json() == from_cli.to_json() == original.to_json()


def test_a_co_animation_keeps_the_single_style_when_a_filter_can_hide_all_of_b(
    monkeypatch, capsys
):
    flags = [
        *_COMPARE,
        "--animate",
        "--anim-max-frames",
        "8",
        "--fixation-index",
        "--fixation-index-font-color",
        "#654321",
        "--compare-fixation-flag",
        "short=hide,threshold_ms=99999",
    ]
    original, reproduced, command = _round_trip(monkeypatch, capsys, flags)
    assert "--fixation-index-font-color" in command
    assert any(
        t.mode == "text" and t.textfont.color == "#654321" for t in original.data
    )
    assert original.to_json() == reproduced.to_json()


def test_a_words_only_first_screen_in_caller_frames_keeps_the_single_replay_style():
    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data

    words, fixations = api.load_scanpath_data(
        *make_multipart_synthetic_data(), names="canonical"
    )
    a, b = ("synthetic", "multipart_demo"), ("b", "multipart_demo")
    words_b = words.assign(participant_id=b[0])
    fix_b = fixations[fixations["screen_id"] == "question"].assign(participant_id=b[0])
    options = {
        "words_b": words_b,
        "fixations_b": fix_b,
        "show_fixation_index": True,
        "fixation_index_font_color": "#654321",
    }
    compact = cs.figure_kwargs(
        options,
        Mode.CO_REPLAY,
        compare=cs.Comparison(b=ComparedReading(participant=b[0], trial=b[1])),
    )
    assert compact["fixation_index_font_color"] == "#654321"

    original = api.animate_scanpath(words, fixations, *a, trial_b=b, **options)
    reproduced = api.animate_scanpath(
        words, fixations, *a, trial_b=b, words_b=words_b, fixations_b=fix_b, **compact
    )
    assert original.to_json() == reproduced.to_json()
    assert any(
        t.mode == "text" and t.textfont.color == "#654321" for t in reproduced.data
    )


def test_a_palette_with_one_class_colour_changed_round_trips(monkeypatch):
    """A palette with one class colour changed: the command spells the
    colours out, and `render` draws the same figure from it."""
    from scanpath_studio.figures.figure_style import palette_settings

    palette = palette_settings("High contrast")
    classes = {**palette["saccade_type_colors"], "regression": "#abcdef"}
    settings = {
        **api.figure_options("static"),
        **{k: v for k, v in palette.items() if k != "word_label_color"},
        "text_color": palette["word_label_color"],
        "saccade_color_mode": "By type",
        "saccade_type_colors": classes,
    }
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings=settings,
        participant=TRIAL[0],
        trial=TRIAL[1],
        canvas=(2560, 1440),
    )
    command, unsupported = cs.cli_snippet(DEMO, state, output="x.html")
    # The figure does not wear the palette, so it is spelt out.
    assert "--palette" not in command and not unsupported
    (from_cli,) = _figures(
        monkeypatch, [shlex.split(command.replace(" \\\n", " "))[1:]]
    )
    words, fixations = api.load_sample_data()  # as `render --sample`, by its own names
    expected = api.plot_scanpath(
        words,
        fixations,
        *TRIAL,
        canvas_size=(2560, 1440),
        **cs.figure_kwargs(settings, Mode.STATIC),
    )
    assert from_cli.to_json() == expected.to_json()


def test_an_integer_flag_is_printed_as_an_integer():
    """`--fixation-index-font-size` and the two colour-bar tick flags are `type=int`, so
    a settings dict holding `12.0` must print `12`, or `render` refuses the
    command."""
    command = api.figure_code(
        flavor="cli",
        show_fixation_index=True,
        show_heatmap=True,
        color_by="duration_ms",
        fixation_index_font_size=12.0,
        fixation_colorbar_tickangle=30.0,
        heatmap_colorbar_tickangle=30.0,
        fixation_colorbar_tickfont_size=14.0,
        heatmap_colorbar_tickfont_size=14.0,
    )
    argv = shlex.split(command.replace(" \\\n", " "))
    args = cli._render_parser().parse_args(argv[2:])
    assert (args.fixation_index_font_size, args.fixation_colorbar_tickangle) == (12, 30)
    assert args.heatmap_colorbar_tickfont_size == 14
    replay = api.figure_code(kind="animation", flavor="cli", anim_max_frames=200.0)
    argv = shlex.split(replay.replace(" \\\n", " "))
    assert cli._render_parser().parse_args(argv[2:]).anim_max_frames == 200


def test_no_hover_measure_is_an_empty_flag_not_a_missing_one(monkeypatch):
    """`word_hover_measure=None` (no measure on hover) is off its default, so
    the command writes it as an empty flag — dropping `None` would show the
    default measure."""
    command = api.figure_code(flavor="cli", word_hover_measure=None)
    assert "--word-hover-measure ''" in command
    seen = _spy(monkeypatch, "plot_scanpath")
    cli.main([*_BASE, "--word-hover-measure", ""])
    assert seen["word_hover_measure"] is None
