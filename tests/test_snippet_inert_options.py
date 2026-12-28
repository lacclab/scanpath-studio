"""Share → Code writes only options that change the figure, spells
"no marking" as Python's ``None``, and never names a palette the figure's
colours don't match."""

from __future__ import annotations

from scanpath_studio import api
from scanpath_studio.figures import code_snippet as cs
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.figure_style import palette_settings

DEMO = cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Bundled demo")


def _code(**figure) -> cs.ReproductionCode:
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings={**api.figure_options("static"), **figure},
        participant="p1",
        trial="t1",
    )
    return cs.reproduction_code(DEMO, state)


def test_a_hand_tuned_figure_has_no_option_that_does_nothing():
    """A figure with *High contrast* applied, then two colours
    changed by hand, the highlight off, and the heatmap and boxes off."""
    palette = palette_settings("High contrast")
    figure = {
        **{k: v for k, v in palette.items() if k != "word_label_color"},
        "text_color": palette["word_label_color"],
        "fixation_color": "#0072B2",
        "saccade_color": "#CC79A7",
        "highlight_column": None,
        "highlight_style": "None",
    }
    code = _code(**figure)
    for inert in (
        "highlight_style",
        "highlight_text_color",
        "saccade_type_colors",
        "heatmap_colorscale",
        "fixation_colorscale",
    ):
        assert inert not in code.python, inert
    assert "highlight_column" not in code.python
    assert "--palette" not in code.cli


def test_no_marking_is_written_as_none():
    code = _code(highlight_style="None", highlight_column="is_in_aspan")
    assert "highlight_style=None," in code.python
    assert "'None'" not in code.python
    assert "--highlight-style none" in code.cli


def test_styling_of_a_layer_that_is_off_is_left_out_and_kept_when_on():
    off = _code(heatmap_colorscale="Greens", fixation_index_font_size=20)
    assert "heatmap_colorscale" not in off.python
    assert "fixation_index_font_size" not in off.python
    on = _code(
        show_heatmap=True,
        show_fixation_index=True,
        heatmap_colorscale="Greens",
        fixation_index_font_size=20,
    )
    assert "heatmap_colorscale='Greens'" in on.python
    assert "fixation_index_font_size=20" in on.python
    assert "--heatmap-colorscale Greens" in on.cli


def test_explicit_still_writes_everything():
    kwargs = cs.figure_kwargs(
        {**api.figure_options("static"), "heatmap_colorscale": "Greens"},
        Mode.STATIC,
        explicit=True,
    )
    assert kwargs["heatmap_colorscale"] == "Greens"


def test_show_every_option_keeps_accepted_comparison_settings():
    for kind in ("comparison", "animation"):
        state = cs.ViewRequest(
            mode=Mode.from_builder(kind, second_reading=True),
            compare=cs.Comparison(b=cs.ComparedReading(participant="b", trial="t")),
            settings={
                **api.figure_options(kind),
                "show_fixation_index": True,
                "fixation_index_font_color": "#ae2345",
            },
        )
        full = cs.reproduction_code(DEMO, state, explicit=True)
        assert "fixation_index_font_color='#ae2345'" in full.python
        assert "--fixation-index-font-color '#ae2345'" in full.cli
