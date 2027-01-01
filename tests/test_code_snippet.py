"""The API / CLI code that reproduces the figure on screen.

The load-bearing tests here are the two round-trips: the emitted Python is
*executed* and its figure compared against the one the settings describe, and
the emitted CLI is *parsed and run* through ``cli.main``. Everything else in
this module only checks that the snippet reads well; those two check it is
true."""

from __future__ import annotations

import ast
import inspect
import json
import shlex

import pytest

from scanpath_studio import api, cli
from scanpath_studio.dataio.corpora import CORPORA
from scanpath_studio.figures import code_snippet as cs
from scanpath_studio.figures.compared_readings import ComparedReading, ReadingFiles
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.plots import palette_slug
from scanpath_studio.ui import url_state
from tests.conftest import (
    APP_SCRIPT,
    infer_fixation_schema,
    infer_raw_gaze_schema,
    infer_word_schema,
)


def _state(kind: str = "static", **overrides) -> cs.ViewRequest:
    """A ViewRequest whose settings are the defaults plus ``figure=`` changes."""
    figure = overrides.pop("figure", {})
    return cs.ViewRequest(
        mode=Mode.from_builder(
            kind,
            second_reading=bool(
                overrides.get("compare") and overrides["compare"].b.trial
            ),
        ),
        settings={**api.figure_options(kind), **figure},
        **{"participant": "p1", "trial": "t1", **overrides},
    )


DEMO = cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Bundled demo")


@pytest.fixture
def lab_fixations(tmp_path):
    path = tmp_path / "lab.csv"
    path.write_text(
        'participant_id,trial_id,x,y,duration_ms,fixation_id,timestamp_ms,"pupil, left"\n'
        "A,1,10,100,110,1,1000,17\nA,1,20,100,120,2,1250,18\n"
        "B,round:2,248,100,110,1,1000,27\nB,round:2,258,100,120,2,1250,28\n"
        "B:round,2,718,100,110,1,1000,37\nB:round,2,728,100,120,2,1250,38\n"
    )
    return path


def _reproduced_traces(source, state, path):
    import re

    command, unsupported = cs.cli_snippet(source, state, output=str(path))
    assert not unsupported
    cli.main(shlex.split(command.replace("\\\n", " "))[1:])
    page = path.read_text()
    # Plotly's document embeds the trace array directly after the figure ID.
    call = list(re.finditer(r'Plotly\.newPlot\(\s*"[^"]+",\s*', page))[-1]
    return json.JSONDecoder().raw_decode(page[call.end() :])[0]


@pytest.mark.parametrize("kind", ["comparison", "animation"])
@pytest.mark.parametrize(
    ("reader", "trial", "first_x"), [("B", "round:2", 248), ("B:round", "2", 718)]
)
def test_generated_command_compares_the_intended_reading(
    lab_fixations, tmp_path, kind, reader, trial, first_x
):
    source = cs.SnippetSource(
        kind=cs.SOURCE_FILES, options={"fixations": [lab_fixations]}
    )
    state = cs.ViewRequest(
        mode=Mode.from_builder(kind, second_reading=True),
        settings=api.figure_options(kind),
        participant="A",
        trial="1",
        compare=cs.Comparison(
            b=ComparedReading(participant=reader, trial=trial), layout="side_by_side"
        ),
    )
    data = _reproduced_traces(source, state, tmp_path / "comparison.html")
    label = "Scanpath B" if kind == "animation" else f"{trial} · {reader}"
    trace = next(
        t for t in data if t.get("name") == label and isinstance(t.get("x"), list)
    )
    assert trace["x"][0] == first_x


@pytest.mark.parametrize("fields", [["duration_ms", "pupil, left"], []])
def test_generated_hover_command_preserves_order_values_and_empty_selection(
    lab_fixations, tmp_path, fields
):
    source = cs.SnippetSource(
        kind=cs.SOURCE_FILES, options={"fixations": [lab_fixations]}
    )
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings={**api.figure_options(), "fixation_hover_fields": fields},
        participant="A",
        trial="1",
    )
    data = _reproduced_traces(source, state, tmp_path / "hover.html")
    trace = next(t for t in data if t.get("name") == "Fixations")
    if fields:
        assert "pupil, left: %{customdata[1]}" in trace["hovertemplate"]
        assert trace["customdata"] == [["110 ms", 17], ["120 ms", 18]]
    else:
        assert trace["hovertemplate"] == "<extra></extra>"
        assert not trace.get("customdata")


# ---------------------------------------------------------------------------
# Only the non-defaults
# ---------------------------------------------------------------------------
def test_untouched_settings_emit_no_figure_kwargs():
    assert figure_kwargs_of(_state()) == {}


def figure_kwargs_of(state: cs.ViewRequest, **kwargs) -> dict:
    return cs.figure_kwargs(state.settings, state.mode, **kwargs)


def test_only_the_changed_options_are_written():
    state = _state(figure={"show_heatmap": True, "color_by": "duration_ms"})
    assert figure_kwargs_of(state) == {
        "show_heatmap": True,
        "color_by": "duration_ms",
    }


def test_explicit_writes_every_option():
    state = _state(figure={"show_heatmap": False})
    explicit = figure_kwargs_of(state, explicit=True)
    # Every figure keyword except the derived ones this module refuses to quote.
    assert set(explicit) == set(api.figure_options("static")) - cs._DERIVED_SETTINGS
    assert explicit["show_heatmap"] is False


def test_a_list_and_a_tuple_of_the_same_numbers_are_the_same_figure():
    """The rail hands back a list where the builder's default is a tuple."""
    default = api.figure_options("static")["marker_size_range"]
    state = _state(figure={"marker_size_range": list(default)})
    assert "marker_size_range" not in figure_kwargs_of(state)


def test_derived_settings_are_never_quoted():
    """`connector_y` is one float per fixation — a snippet full of numbers
    that `drift_connectors=True` recomputes anyway."""
    state = _state(
        figure={"show_connectors": True, "connector_y": tuple(range(400))},
        drift_correction="warp",
        drift_connectors=True,
    )
    code = cs.reproduction_code(DEMO, state)
    assert "connector_y" not in code.python
    assert "drift_connectors=True" in code.python


# ---------------------------------------------------------------------------
# What the snippets can't promise
# ---------------------------------------------------------------------------
def test_an_uploaded_stimulus_image_becomes_a_placeholder():
    state = _state(figure={"stimulus_image": "data:image/png;base64," + "A" * 5000})
    code = cs.reproduction_code(DEMO, state)
    assert "base64" not in code.python
    assert cs._IMAGE_PLACEHOLDER in code.python
    assert any("stimulus image" in note for note in code.caveats)


def test_the_demos_raw_gaze_is_loaded_not_faked():
    """Raw gaze is a third *frame*, not a keyword — so the snippet
    loads the table and hands it over, rather than writing `show_raw_gaze=`
    (which draws nothing without one) or leaving the layer off."""
    state = _state(figure={"show_raw_gaze": True})
    code = cs.reproduction_code(DEMO, state)
    assert "show_raw_gaze" not in code.python
    assert "raw_gaze = sps.load_sample_raw_gaze()" in code.python
    assert "    raw_gaze=raw_gaze," in code.python
    assert "--sample-raw-gaze" in code.cli
    assert not code.caveats and not code.cli_unsupported


def test_a_raw_gaze_file_is_named_in_both_forms():
    source = cs.SnippetSource(
        kind=cs.SOURCE_FILES,
        options={
            "words": ["w.csv"],
            "fixations": ["f.csv"],
            "raw_gaze": ["gaze.csv"],
            "raw_gaze_schema": {"trial": "TRIAL", "x": "X", "y": "Y"},
        },
    )
    code = cs.reproduction_code(source, _state(figure={"show_raw_gaze": True}))
    assert "sps.load_raw_gaze('gaze.csv', raw_gaze_schema=" in code.python
    flat = _one_line(code.cli)
    assert "--raw-gaze gaze.csv" in flat
    assert "--raw-gaze-schema" in flat
    assert not code.caveats


def test_an_uploaded_raw_gaze_table_is_a_placeholder_and_a_caveat():
    source = cs.SnippetSource(kind=cs.SOURCE_UNKNOWN)
    code = cs.reproduction_code(source, _state(figure={"show_raw_gaze": True}))
    assert "sps.load_raw_gaze('raw_gaze.csv')" in code.python
    assert "--raw-gaze raw_gaze.csv" in code.cli
    assert any("raw gaze" in note for note in code.caveats)


def test_a_replay_loads_its_raw_gaze():
    code = cs.reproduction_code(
        DEMO, _state("animation", figure={"show_raw_gaze": True})
    )
    assert "raw_gaze=raw_gaze" in code.python
    assert "--sample-raw-gaze" in code.cli
    assert not any("raw gaze" in note for note in code.caveats)


def test_a_comparison_loads_its_raw_gaze():
    """`compare_scanpaths` takes the samples, like `plot_scanpath`."""
    state = _state(
        "comparison",
        figure={"show_raw_gaze": True},
        compare=cs.Comparison(b=ComparedReading(participant="p2", trial="t2")),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "raw_gaze = sps.load_sample_raw_gaze()" in code.python
    assert "    raw_gaze=raw_gaze," in code.python
    assert "raw_gaze_b" not in code.python
    assert "--sample-raw-gaze" in code.cli
    assert "--compare-raw-gaze" not in code.cli


def _with_c_and_d(b_dataset: str | None, c_dataset: str, d_dataset: str | None):
    """A comparison whose C (and D) come from ``c_dataset`` (``d_dataset``),
    loaded in the app: placeholders, read with C's mapping."""
    files = ReadingFiles(schemas={"word_schema": {"word_id": "IA_ID"}})
    extras = [ComparedReading("pc", "tc", dataset=c_dataset, slot=2, files=files)]
    if d_dataset is not None:
        extras.append(
            ComparedReading("pd", "td", dataset=d_dataset, slot=3, files=files)
        )
    b = ComparedReading(
        "pb", "tb", dataset=b_dataset, files=files if b_dataset else ReadingFiles()
    )
    return _state("comparison", compare=cs.Comparison(b=b, extras=tuple(extras)))


def test_a_later_scanpath_from_another_dataset_is_loaded_from_its_tables():
    """C of another dataset is looked up in that dataset's tables in both
    halves, as a second dataset's B is, and the notes say whose it is and
    which placeholders to point at its files."""
    code = cs.reproduction_code(DEMO, _with_c_and_d(None, "Corpus X", None))
    assert "# Scanpath C is from another dataset, Corpus X." in code.python
    assert "words_c, fixations_c = sps.load_scanpath_data(\n    'C_WORDS'," in (
        code.python
    )
    assert "    word_schema={\n        'word_id': 'IA_ID',\n    }," in code.python
    assert (
        "sps.CompareScanpath(('pc', 'tc'), words=words_c, fixations=fixations_c, "
        "dataset='Corpus X')"
    ) in code.python
    argv = shlex.split(code.cli)
    for flag, value in (
        ("--compare-words-c", "C_WORDS"),
        ("--compare-fixations-c", "C_FIXATIONS"),
        ("--compare-dataset-name-c", "Corpus X"),
        ("--compare-word-schema-c", '{"word_id":"IA_ID"}'),
    ):
        assert argv[argv.index(flag) + 1] == value
    (note,) = [n for n in code.caveats if "Scanpath C" in n]
    assert "`pc` is a participant in that dataset" in note
    assert "`C_WORDS` / `C_FIXATIONS`" in note


def test_readings_of_one_other_dataset_load_its_tables_once():
    """B, C and D of the same other dataset share one load in Python, and
    the CLI points each reading's flags at the same placeholders."""
    code = cs.reproduction_code(DEMO, _with_c_and_d("Corpus X", "Corpus X", "Corpus Y"))
    assert code.python.count("sps.load_scanpath_data(") == 2
    assert "words=words_b, fixations=fixations_b, dataset='Corpus X'" in code.python
    assert "words=words_d, fixations=fixations_d, dataset='Corpus Y'" in code.python
    argv = shlex.split(code.cli)
    assert argv[argv.index("--compare-words-c") + 1] == "B_WORDS"
    assert argv[argv.index("--compare-words-d") + 1] == "D_WORDS"
    notes = [n for n in code.caveats if n.startswith("Scanpath C")]
    assert notes and "C_WORDS" not in notes[0]


def test_a_d_whose_c_is_absent_takes_c_s_flags():
    """``render`` letters C and D by ``--compare-extra``'s order, so a D the
    app draws without a C is C on the command line."""
    files = ReadingFiles()
    state = _state(
        "comparison",
        compare=cs.Comparison(
            b=ComparedReading("pb", "tb"),
            extras=(
                ComparedReading("pd", "td", dataset="Corpus Y", slot=3, files=files),
            ),
        ),
    )
    code = cs.reproduction_code(DEMO, state)
    argv = shlex.split(code.cli)
    assert argv[argv.index("--compare-words-c") + 1] == "D_WORDS"
    assert "--compare-words-d" not in argv
    assert "words_d, fixations_d = sps.load_scanpath_data(" in code.python


def test_render_print_code_rebuilds_c_from_its_own_dataset(
    monkeypatch, capsys, tmp_path
):
    """The recipe ``render --print-code`` prints for a C of another dataset
    draws the figure ``render`` drew."""
    words, fixations = api.load_sample_data(names="canonical")
    words_c, fix_c = tmp_path / "words_c.csv", tmp_path / "fix_c.csv"
    words.to_csv(words_c, index=False)
    fixations.to_csv(fix_c, index=False)
    trials = api.list_trials(words, fixations)
    (pa, ta), (pb, tb) = trials.iloc[0], trials.iloc[1]
    argv = [
        "render",
        "--sample",
        "-p",
        str(pa),
        "-t",
        str(ta),
        "--compare-participant",
        str(pb),
        "--compare-trial",
        str(tb),
        "--compare-extra",
        f"{pa}:{ta}",
        "--compare-words-c",
        str(words_c),
        "--compare-fixations-c",
        str(fix_c),
        "--compare-dataset-name-c",
        "Pilot",
        "--compare-canvas-c",
        "2560x1440",
        "--print-code",
        "python",
        "-o",
        str(tmp_path / "c.html"),
    ]
    rendered = _rendered_figures(monkeypatch, [argv])
    printed = capsys.readouterr().out
    exec(compile(printed, "<printed Python>", "exec"), {})  # noqa: S102
    assert _figure_fingerprint(rendered[1]) == _figure_fingerprint(rendered[0])


def test_render_print_code_rebuilds_c_s_own_samples(monkeypatch, capsys, tmp_path):
    """C's samples, which `render` draws under C, are loaded by both printed
    recipes, so each draws the figure `render` drew."""
    words, fixations = api.load_sample_data(names="canonical")
    samples = api.load_sample_raw_gaze(names="canonical")
    paths = {}
    for name, frame in (("w", words), ("f", fixations), ("g", samples)):
        paths[name] = str(tmp_path / f"{name}_c.csv")
        frame.to_csv(paths[name], index=False)
    trials = api.list_trials(words, fixations)
    (pa, ta), (pb, tb) = trials.iloc[0], trials.iloc[1]
    argv = [
        "render",
        "--sample",
        "-p",
        str(pa),
        "-t",
        str(ta),
        "--compare-participant",
        str(pb),
        "--compare-trial",
        str(tb),
        "--compare-extra",
        f"{pa}:{ta}",
        "--compare-words-c",
        paths["w"],
        "--compare-fixations-c",
        paths["f"],
        "--compare-raw-gaze-c",
        paths["g"],
        "--compare-canvas-c",
        "2560x1440",
        "--compare-layout",
        "side-by-side",
        "-o",
        str(tmp_path / "c.html"),
    ]
    rendered = _rendered_figures(monkeypatch, [[*argv, "--print-code", "both"]])
    assert any("raw gaze" in str(trace.name) for trace in rendered[0].data)
    python, command = capsys.readouterr().out.split("\n\nscanpath-studio render", 1)
    assert "raw_gaze_c = sps.load_raw_gaze(" in python
    exec(compile(python, "<printed Python>", "exec"), {})  # noqa: S102
    printed_argv = shlex.split("scanpath-studio render" + command.replace("\\\n", ""))
    assert "--compare-raw-gaze-c" in printed_argv
    rendered += _rendered_figures(monkeypatch, [printed_argv[1:]])
    expected = _figure_fingerprint(rendered[0])
    assert _figure_fingerprint(rendered[1]) == expected
    assert _figure_fingerprint(rendered[2]) == expected


@pytest.mark.parametrize(
    ("paths", "named"), [(("b_gaze.csv",), "b_gaze.csv"), ((), "B_RAW_GAZE")]
)
def test_a_second_datasets_raw_gaze_is_loaded_as_b(paths, named):
    """B's own samples, by path when there is one, else a placeholder
    that the caveats own up to."""
    state = _state(
        "comparison",
        figure={"show_raw_gaze": True},
        compare=cs.Comparison(
            b=ComparedReading(
                participant="p2",
                trial="t2",
                dataset="Lab B",
                files=ReadingFiles(raw_gaze=paths),
            )
        ),
    )
    code = cs.reproduction_code(DEMO, state)
    assert f"raw_gaze_b = sps.load_raw_gaze({named!r})" in code.python
    assert "    raw_gaze_b=raw_gaze_b," in code.python
    assert f"--compare-raw-gaze {named}" in code.cli.replace(" \\\n ", " ")
    placeholder_noted = any("Scanpath B's raw gaze" in n for n in code.caveats)
    assert placeholder_noted == (not paths)


def test_an_uploaded_dataset_says_it_cannot_name_the_files():
    source = cs.SnippetSource(kind=cs.SOURCE_UNKNOWN, note=cs.UNKNOWN_SOURCE_NOTE)
    code = cs.reproduction_code(source, _state())
    assert cs.UNKNOWN_SOURCE_NOTE in code.caveats
    assert "load_scanpath_data" in code.python


def test_settings_with_no_render_flag_are_named_not_dropped(monkeypatch):
    """Every figure option has a flag, so the mechanism is driven by taking
    one away — it is what a future option without a flag hits."""
    monkeypatch.delitem(cs._CLI_EMITTERS, "fixation_color_range")
    # A colour range is drawn only on fixations coloured by a value.
    state = _state(
        figure={"fixation_color_range": (1.0, 5.0), "color_by": "duration_ms"}
    )
    code = cs.reproduction_code(DEMO, state)
    assert "fixation_color_range=(1.0, 5.0)" in code.python
    assert "fixation_color_range" in code.cli_unsupported
    assert "fixation_color_range" not in code.cli


def test_the_fixation_index_window_reaches_both_forms():
    """`fixation_index_range` has a `render` flag, `--fixation-index-range START:END`, so
    the CLI form draws it rather than naming it, and the two forms describe the
    same figure."""
    code = cs.reproduction_code(DEMO, _state(fixation_index_range=(3, 9)))
    assert "fixation_index_range=(3, 9)" in code.python
    assert "--fixation-index-range 3:9" in code.cli
    assert "fixation_index_range" not in code.cli_unsupported


def test_the_replay_takes_the_fixation_index_window_too():
    """`animate_scanpath` has the same parameter, so the flag is not static-only."""
    code = cs.reproduction_code(
        DEMO, _state(kind="animation", fixation_index_range=(3, 9))
    )
    assert "--animate" in code.cli
    assert "fixation_index_range=(3, 9)" in code.python
    assert "--fixation-index-range 3:9" in code.cli


def test_the_critical_span_pair_reaches_the_cli():
    """`highlight_column` + `highlight_style` have `render` flags too."""
    code = cs.reproduction_code(
        DEMO,
        _state(
            figure={
                "highlight_column": "is_critical",
                "highlight_style": "Mark border",
            }
        ),
    )
    assert "--highlight-column is_critical" in code.cli
    assert "--highlight-style mark-border" in code.cli
    assert not code.cli_unsupported


def test_a_highlight_column_is_written_and_highlighting_nothing_is_the_default():
    """Nothing is highlighted by default, so `highlight_column=None` writes no
    flag, while a named column reaches both the CLI and the Python call."""
    code = cs.reproduction_code(DEMO, _state(figure={"highlight_column": None}))
    assert "--highlight-column" not in code.cli
    assert "highlight_column" not in code.python
    code = cs.reproduction_code(
        DEMO, _state(figure={"highlight_column": "is_in_aspan"})
    )
    assert "--highlight-column is_in_aspan" in code.cli
    assert "highlight_column='is_in_aspan'" in code.python


def test_the_fixation_flags_reach_the_cli_one_category_per_flag():
    code = cs.reproduction_code(
        DEMO,
        _state(
            figure={
                "fixation_flags": {
                    "short": {"mode": "Hide", "threshold_ms": 80.0},
                    "long": {"mode": "Off", "threshold_ms": 800.0},
                    "oob": {"mode": "Highlight", "symbol": "x", "color": "#ff0000"},
                }
            }
        ),
    )
    assert "--fixation-flags short=hide,threshold_ms=80" in code.cli
    # An Off category is the builder's default, so it is not written at all.
    assert "long=" not in code.cli
    # The `#` in a colour makes shlex quote the whole value — which is the point
    # of quoting it, since an unquoted `#` starts a shell comment.
    assert "--fixation-flags 'oob=highlight,symbol=x,color=#ff0000'" in code.cli
    assert "fixation_flags" not in code.cli_unsupported


def test_the_replay_takes_the_span_column_it_can_draw():
    """The replay takes `highlight_column` as a text channel; there is no
    border overlay there, so `highlight_style` is not one of the animation
    builder's options at all and never reaches either form."""
    code = cs.reproduction_code(
        DEMO,
        _state(kind="animation", figure={"highlight_column": "is_critical"}),
    )
    assert "--highlight-column is_critical" in code.cli
    assert "--highlight-style" not in code.cli


# ---------------------------------------------------------------------------
# Shape
# ---------------------------------------------------------------------------
def test_a_wrapped_command_never_splits_a_flag_from_its_value():
    state = _state(
        figure={
            "color_by": "duration_ms",
            "show_heatmap": False,
            "fixation_colorscale": "Blues",
            "heatmap_colorscale": "Greens",
            "saccade_color": "#123456",
            "fixation_symbol": "square",
        },
        canvas=(2560, 1440),
        title="A rather long figure title, to force the wrap",
    )
    command = cs.reproduction_code(DEMO, state).cli
    assert " \\\n" in command  # it did wrap
    for line in command.split(" \\\n"):
        tokens = shlex.split(line.strip())
        assert tokens, line
        # A continuation line always opens on a flag, never on a bare value that
        # belongs to the previous line's flag.
        assert tokens[0].startswith("-") or tokens[0] == "scanpath-studio"


def test_a_title_with_spaces_survives_the_shell():
    state = _state(title="Reader p1 — 'Adv' 1")
    command = cs.reproduction_code(DEMO, state).cli
    tokens = shlex.split(command.replace(" \\\n", " "))
    assert tokens[tokens.index("--title") + 1] == "Reader p1 — 'Adv' 1"


@pytest.mark.parametrize(
    "kind, func",
    [("static", "plot_scanpath"), ("animation", "animate_scanpath")],
)
def test_each_kind_calls_its_own_builder(kind, func):
    code = cs.reproduction_code(DEMO, _state(kind))
    assert f"sps.{func}(" in code.python


def test_a_comparison_names_both_scanpaths():
    state = _state(
        "comparison",
        compare=cs.Comparison(
            b=ComparedReading(participant="p2", trial="t2"),
            layout="side_by_side",
            compare_stimulus="a",
        ),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "sps.compare_scanpaths(" in code.python
    assert "('p1', 't1')" in code.python
    assert "('p2', 't2')" in code.python
    assert "layout='side_by_side'" in code.python
    assert "--compare-participant p2 --compare-trial t2" in _one_line(code.cli)
    # The settings vocabulary's `side_by_side` is `side-by-side` on the CLI.
    assert "--layout side-by-side" in code.cli


def test_an_animation_carries_its_playback_settings():
    code = cs.reproduction_code(
        DEMO, _state("animation", playback_speed=2.0, autoplay=False)
    )
    assert "playback_speed=2.0" in code.python
    assert "autoplay=False" in code.python
    assert "--animate" in code.cli
    assert "--playback-speed 2" in code.cli
    assert "--no-autoplay" in code.cli


# ---------------------------------------------------------------------------
# The data half
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "source, expect_python, expect_cli",
    [
        (cs.SnippetSource(kind=cs.SOURCE_DEMO), "load_sample_data()", "--sample"),
        (
            cs.SnippetSource(kind="potec", options={"root": "d/PoTeC"}),
            "load_potec(",
            "--potec d/PoTeC",
        ),
        (
            cs.SnippetSource(
                kind=cs.SOURCE_ONESTOP,
                options={"root": "d/OneStop", "regime": "repeated", "parts": ["QA"]},
            ),
            "load_onestop(",
            "--onestop-regime repeated",
        ),
        (
            cs.SnippetSource(kind=cs.SOURCE_MULTIPLEYE, options={"root": "d/MPE"}),
            "load_multipleye(",
            "--multipleye d/MPE",
        ),
        (
            cs.SnippetSource(
                kind=cs.SOURCE_FILES,
                options={"words": ["w.csv"], "fixations": ["f1.csv", "f2.csv"]},
            ),
            "load_scanpath_data(",
            "--fixations f1.csv f2.csv",
        ),
    ],
)
def test_each_source_writes_both_halves_of_its_loader(
    source, expect_python, expect_cli
):
    code = cs.reproduction_code(source, _state())
    assert expect_python in code.python
    assert expect_cli in code.cli.replace(" \\\n ", " ")


def test_a_source_with_no_render_flags_says_so():
    """The synthetic fixture is importable but not loadable from `render`."""
    code = cs.reproduction_code(cs.SnippetSource(kind=cs.SOURCE_SYNTHETIC), _state())
    assert "load_synthetic_data()" in code.python
    assert any("synthetic" in name for name in code.cli_unsupported)


# ---------------------------------------------------------------------------
# The emitter table can't drift from the parser
# ---------------------------------------------------------------------------
def test_every_cli_emitter_names_a_real_figure_option():
    # Across every kind, not just "static": the animation frame budget is a
    # real option with a real flag, and it exists only in the animation set.
    valid = set().union(*(api.figure_options(kind) for kind in cs.KINDS))
    assert set(cs._CLI_EMITTERS) <= valid


def test_every_render_flag_for_a_published_option_has_an_emitter():
    """The inverse of the table test above.

    A key that reaches `settings` but has no `_CLI_EMITTERS` entry is dropped
    from the command *and* reported as unsupported — a false warning next to a
    command that renders a different figure."""
    parser = cli._render_parser()
    dests = {action.dest for action in parser._actions}
    # Written by hand in `cli_snippet`'s comparison block rather than through
    # the table, because they ride on `--compare-participant` rather than standing alone.
    by_hand = {"compare_stimulus", "layout", "trial_labels"}
    for kind in cs.KINDS:
        for key in api.figure_options(kind):
            if key in cs._DERIVED_SETTINGS:
                continue
            if key in by_hand:
                continue
            if key in dests and key not in cs._CLI_EMITTERS:
                raise AssertionError(
                    f"`render` has --{key.replace('_', '-')} but no emitter, so "
                    f"a {kind} snippet drops it and calls it unsupported."
                )


def test_every_flag_a_snippet_can_emit_is_a_real_render_flag():
    """The one thing that would make a copied command fail outright."""
    parser = cli._render_parser()
    known = {option for action in parser._actions for option in action.option_strings}
    state = _state(
        figure={
            key: value
            for key, value in api.figure_options("static").items()
            if key not in cs._DERIVED_SETTINGS
        },
        # The experimental pair: emitted only when `_render_parser` also has them.
        drift_correction="warp",
        drift_connectors=True,
    )
    command = cs.reproduction_code(DEMO, state, explicit=True).cli
    emitted = {
        token
        for token in shlex.split(command.replace(" \\\n", " "))
        if token.startswith("--")
    }
    assert emitted <= known, sorted(emitted - known)


def _emitted_keywords(snippet: str) -> set[str]:
    """The keyword names of the `sps.<builder>(...)` call in a snippet."""
    tree = ast.parse(snippet)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in cs._API_FUNCTION.values()
        ):
            return {kw.arg for kw in node.keywords if kw.arg}
    raise AssertionError(f"no builder call in:\n{snippet}")


@pytest.mark.parametrize("kind", cs.KINDS)
def test_every_keyword_a_snippet_emits_is_one_its_builder_accepts(kind):
    """The failure this catches is a snippet that raises on its first line.

    `compare_scanpaths` takes no `drift_connectors` — the connector layer is
    the static builder's alone — so emitting it from a state carrying it would
    make a call that `_reject_unknown_options` refuses. Both builders that draw a B take
    its `screen_b`."""
    state = _state(
        kind,
        screen="page_1",
        canvas=(1920, 1080),
        base_font_size=20,
        font_family="Courier New",
        title="T",
        caption="C",
        fixation_index_range=(1, 9),
        drift_correction="warp",
        drift_connectors=True,
        playback_speed=2.0,
        autoplay=False,
        compare=cs.Comparison(
            b=ComparedReading(participant="p2", trial="t2", screen="page_2")
        ),
    )
    builder = getattr(api, cs._API_FUNCTION[kind])
    accepted = set(inspect.signature(builder).parameters) | set(
        api.figure_options(kind)
    )
    emitted = _emitted_keywords(
        cs.python_snippet(DEMO, state, explicit=True, output="out.png")
    )
    assert emitted <= accepted, sorted(emitted - accepted)


# ---------------------------------------------------------------------------
# The round-trips — the snippet is executed, not just read
# ---------------------------------------------------------------------------
def _figure_fingerprint(fig) -> tuple:
    """Enough of a figure to tell two renderings apart, and stable across runs.

    Deliberately reaches into marker/line **style**, not just the trace list: a
    dropped `fixation_symbol` or `saccade_color` changes neither the number of
    traces nor their names, so a coarser fingerprint would pass while the
    snippet quietly rebuilt a different-looking figure."""

    def style(trace) -> tuple:
        marker = getattr(trace, "marker", None)
        line = getattr(trace, "line", None)
        return (
            trace.type,
            str(trace.name),
            str(getattr(marker, "symbol", None)),
            str(getattr(marker, "color", None)),
            str(getattr(marker, "opacity", None)),
            str(getattr(marker, "colorscale", None)),
            str(getattr(line, "color", None)),
            str(getattr(line, "width", None)),
            str(getattr(line, "dash", None)),
            len(
                getattr(trace, "x", None)
                if getattr(trace, "x", None) is not None
                else ()
            ),
        )

    return (
        tuple(sorted(style(trace) for trace in fig.data)),
        len(fig.layout.shapes or ()),
        len(fig.layout.annotations or ()),
        str(fig.layout.title.text),
    )


CHANGED = {
    "show_heatmap": False,
    "show_word_boxes": False,
    "color_by": "duration_ms",
    "fixation_symbol": "square",
    "saccade_color": "#123456",
    "saccade_width": 3.0,
}


@pytest.fixture()
def demo_trial():
    words, fixations = api.load_sample_data(names="canonical")
    combos = api.list_trials(words, fixations)
    row = combos.iloc[0]
    return words, fixations, str(row["participant_id"]), str(row["trial_id"])


def test_the_python_snippet_rebuilds_the_same_figure(demo_trial):
    words, fixations, participant, trial = demo_trial
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings={**api.figure_options("static"), **CHANGED},
        participant=participant,
        trial=trial,
        canvas=(2560, 1440),
        title="Round trip",
    )
    snippet = cs.python_snippet(DEMO, state)
    namespace: dict = {}
    exec(compile(snippet, "<snippet>", "exec"), namespace)  # noqa: S102

    expected = api.plot_scanpath(
        words,
        fixations,
        participant=participant,
        trial=trial,
        canvas_size=(2560, 1440),
        title="Round trip",
        **CHANGED,
    )
    assert _figure_fingerprint(namespace["fig"]) == _figure_fingerprint(expected)


def test_the_cli_snippet_parses_and_runs(tmp_path, demo_trial):
    _words, _fixations, participant, trial = demo_trial
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings={**api.figure_options("static"), **CHANGED},
        participant=participant,
        trial=trial,
        canvas=(2560, 1440),
    )
    out = tmp_path / "roundtrip.html"
    command = cs.cli_snippet(DEMO, state, output=str(out))[0]
    argv = shlex.split(command.replace(" \\\n", " "))
    assert argv[:2] == ["scanpath-studio", "render"]
    cli.main(argv[1:])
    assert out.exists() and out.stat().st_size > 0


def test_an_animation_cli_snippet_replays_the_same_figure(
    tmp_path, monkeypatch, demo_trial
):
    """`render --animate` forwards every animation option the snippet names —
    the marker shape, the flat colour and `--color-by` among them. Executed,
    the command has to hand the replay what the snippet names."""
    _words, _fixations, participant, trial = demo_trial
    changed = {
        "fixation_symbol": "diamond",
        "fixation_color": "#aa0000",
        "color_by": "duration_ms",
        "fixation_colorscale": "Viridis",
        "marker_size_range": (4, 12),
    }
    state = cs.ViewRequest(
        mode=Mode.REPLAY,
        settings={**api.figure_options("animation"), **changed},
        participant=participant,
        trial=trial,
    )
    command, unsupported = cs.cli_snippet(
        DEMO, state, output=str(tmp_path / "anim.html")
    )
    assert not unsupported
    seen: dict = {}
    real = api.animate_scanpath

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "animate_scanpath", spy)
    cli.main(shlex.split(command.replace(" \\\n", " "))[1:])
    for key, value in changed.items():
        assert cs._comparable(seen.get(key)) == cs._comparable(value), key


def test_the_cli_prints_the_recipe_for_its_own_invocation(tmp_path, capsys):
    out = tmp_path / "printed.html"
    cli.main(
        [
            "render",
            "--sample",
            "--heatmap",
            "--color-by",
            "duration_ms",
            "--print-code",
            "both",
            "-o",
            str(out),
        ]
    )
    printed = capsys.readouterr().out
    assert "sps.plot_scanpath(" in printed
    assert "show_heatmap=True" in printed
    assert "--show-heatmap" in printed
    # `--print-code` is additive: the figure is still rendered.
    assert out.exists()


# ---------------------------------------------------------------------------
# The headless API
# ---------------------------------------------------------------------------
def test_figure_code_matches_the_module_it_wraps():
    # `figure_code` fills in the demo's own monitor, the canvas `render
    # --sample` assumes, so the module call it is compared with names it too.
    python = api.figure_code(participant="p1", trial="t1", show_heatmap=False)
    assert python == cs.python_snippet(
        DEMO,
        _state(figure={"show_heatmap": False}, canvas=(2560, 1440)),
        output="scanpath.png",
    )


def test_figure_code_with_no_trial_draws_what_render_draws(tmp_path, monkeypatch):
    """With no ids, both halves draw the same figure: the Python half names the
    trial and the canvas the CLI half renders (the first trial at 2560×1440),
    not `participant=''` (no such trial) and a canvas estimated from the data."""
    figures: list = []

    def capture(fig, path, **_kwargs):
        figures.append(fig)
        return path

    monkeypatch.setattr(api, "save_figure", capture)
    python = api.figure_code(show_heatmap=False)
    exec(compile(python, "<snippet>", "exec"), {})  # noqa: S102
    command = api.figure_code(show_heatmap=False, flavor="cli", output="x.html")
    cli.main(shlex.split(command.replace(" \\\n", " "))[1:])
    python_fig, cli_fig = figures
    assert _figure_fingerprint(python_fig) == _figure_fingerprint(cli_fig)
    assert python_fig.layout.width == cli_fig.layout.width


def test_figure_code_names_a_trial_half_given(monkeypatch):
    python = api.figure_code(participant="l7_183")
    assert "trials.iloc[:, 0] == 'l7_183'" in python
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **kwargs: path)
    namespace: dict = {}
    exec(compile(python, "<snippet>", "exec"), namespace)  # noqa: S102
    assert namespace["participant"] == "l7_183"


def test_figure_code_writes_an_animation_to_html(tmp_path, monkeypatch):
    """`render --animate` refuses anything but HTML, so `figure_code` cannot
    write `scanpath.png` for every kind."""
    command = api.figure_code(kind="animation", flavor="cli")
    assert command.rstrip().endswith("-o scanpath.html")
    monkeypatch.chdir(tmp_path)
    cli.main(shlex.split(command.replace(" \\\n", " "))[1:])
    assert (tmp_path / "scanpath.html").is_file()


@pytest.mark.parametrize("kind", ["comparison", "animation"])
def test_figure_code_keeps_b_fixation_window(kind):
    both = api.figure_code(
        kind=kind,
        participant="p1",
        trial="t1",
        compare=("p2", "t2"),
        fixation_index_range_b=(5, 30),
        flavor="both",
    )
    assert "fixation_index_range_b=(5, 30)" in both
    assert "--fixation-index-range-b 5:30" in both
    # Without a B there is no window of B's to write.
    alone = api.figure_code(kind=kind, fixation_index_range_b=(5, 30), flavor="both")
    assert "fixation_index_range_b" not in alone and "compare-fix-index" not in alone


def test_co_replay_code_keeps_numeric_zero_id_labels_and_stimulus():
    code = api.figure_code(
        kind="animation",
        compare=("b", 0),
        compare_screen="page",
        compare_labels=("Left", "Right"),
        compare_stimulus="b",
        flavor="both",
    )
    for option in (
        "trial_b=('b', '0')",
        "screen_b='page'",
        "label_a='Left'",
        "label_b='Right'",
        "compare_stimulus='b'",
        "--compare-trial 0",
        "--compare-screen page",
        "--label-a Left",
        "--label-b Right",
        "--compare-stimulus b",
    ):
        assert option in code


def test_empty_replay_target_drops_b_window_from_both_forms():
    code = api.figure_code(
        kind="animation",
        compare=("b", ""),
        fixation_index_range_b=(1, 2),
        flavor="both",
    )
    for option in (
        "trial_b=",
        "fixation_index_range_b=",
        "--compare-trial",
        "--compare-fixation-index-range",
    ):
        assert option not in code


@pytest.mark.parametrize(
    ("kind", "target", "ids"),
    [
        ("comparison", None, ("PARTICIPANT_B", "TRIAL_B")),
        ("animation", ("", "t"), ("PARTICIPANT_B", "t")),
    ],
)
def test_comparison_templates_identify_missing_ids(kind, target, ids):
    both = api.figure_code(kind=kind, compare=target, flavor="both")
    assert repr(ids) in both
    assert f"--compare-participant {ids[0]}" in both
    assert f"--compare-trial {ids[1]}" in both
    assert "Fill in the missing participant or trial ID" in both


def test_comparison_template_keeps_settings_for_the_missing_reading():
    both = api.figure_code(
        kind="comparison",
        compare_layout="stacked",
        compare_labels=("Left", "Right"),
        compare_dataset="Pilot B",
        compare_screen="second",
        compare_source_options={"words": "bwords.csv", "fixations": "bfix.csv"},
        flavor="both",
    )
    for argument in (
        "layout='stacked'",
        "labels=('Left', 'Right')",
        "screen_b='second'",
        "--layout stacked",
        "--label-b Right",
        "--compare-screen second",
        "--compare-words bwords.csv",
    ):
        assert argument in both


def test_figure_code_flavours():
    both = api.figure_code(participant="p1", trial="t1", flavor="both")
    assert "sps.plot_scanpath(" in both
    assert "scanpath-studio render" in both
    assert api.figure_code(flavor="cli").startswith("scanpath-studio render")


def test_figure_code_rejects_a_misspelled_option():
    with pytest.raises(TypeError, match="show_heatmp"):
        api.figure_code(show_heatmp=False)


def test_figure_code_rejects_an_unknown_flavour():
    with pytest.raises(ValueError, match="flavor"):
        api.figure_code(flavor="perl")


def test_a_palette_is_expanded_not_named():
    """`palette` is a preset over colour keys, not a figure keyword — a snippet
    that named it would drift the moment the preset's values changed."""
    code = api.figure_code(palette="Print / grayscale")
    assert "palette=" not in code
    assert "saccade_color=" in code


def _rendered_figures(monkeypatch, argv_list) -> list:
    """Run each ``render`` argv with `save_figure` capturing the figure."""
    figures: list = []

    def capture(fig, path, **_kwargs):
        figures.append(fig)
        return path

    monkeypatch.setattr(api, "save_figure", capture)
    for argv in argv_list:
        cli.main(argv)
    return figures


@pytest.mark.parametrize("kind", ["comparison", "animation"])
@pytest.mark.parametrize("override", [False, True])
def test_print_palette_reproduces_both_readers(
    monkeypatch, capsys, tmp_path, lab_fixations, kind, override
):
    path = str(tmp_path / "pair.html")
    args = [
        "render",
        "--fixations",
        str(lab_fixations),
        "-p",
        "A",
        "-t",
        "1",
        "--compare-participant",
        "B",
        "--compare-trial",
        "round:2",
        "--palette",
        "print",
        "--print-code",
        "python",
        "-o",
        path,
    ]
    if kind == "animation":
        args.append("--animate")
    options = {}
    if override:
        options["style_b"] = {
            "hollow_fixations": False,
            "saccade_style": "solid",
            "fixation_opacity": 0,
        }
        args += [
            "--style-b",
            "hollow_fixations=false,saccade_style=solid,fixation_opacity=0",
        ]

    rendered = _rendered_figures(monkeypatch, [args])
    original = rendered[0]
    printed = capsys.readouterr().out
    exec(compile(printed, "<printed Python>", "exec"), {})  # noqa: S102
    assert _figure_fingerprint(rendered[1]) == _figure_fingerprint(original)

    command = api.figure_code(
        kind=kind,
        source="files",
        source_options={"fixations": [str(lab_fixations)]},
        participant="A",
        trial="1",
        compare=("B", "round:2"),
        palette="print",
        flavor="cli",
        output=path,
        **options,
    )
    cli.main(shlex.split(_one_line(command))[1:])
    assert _figure_fingerprint(rendered[2]) == _figure_fingerprint(original)
    label = "Scanpath B" if kind == "animation" else "round:2 · B"
    marks = next(
        t.marker for t in original.data if t.mode == "markers" and t.name == label
    )
    assert (marks.color, marks.opacity) == (
        ("#666666", 0.0) if override else ("rgba(0,0,0,0)", 0.7)
    )


@pytest.mark.parametrize("palette", ["Print / grayscale", "High contrast"])
def test_a_palette_choice_reproduces_through_the_cli(
    tmp_path, monkeypatch, capsys, palette
):
    """A palette rewrites the five class colours. Spelled as
    `--saccade-type-color` flags they would imply *By type*, printing a command
    that recolours saccades by type (and names `text_color` /
    `highlight_text_color` unsupported), so the CLI form names the palette
    instead, and executed it draws the same figure."""
    original = [
        "render",
        "--sample",
        "--palette",
        palette,
        "--print-code",
        "cli",
        "-o",
        str(tmp_path / "a.html"),
    ]
    _rendered_figures(monkeypatch, [original])
    printed = capsys.readouterr().out
    assert "--saccade-type-colors" not in printed
    assert "No `render` flag" not in printed
    assert f"--palette {palette_slug(palette)}" in printed  # a slug: no quotes
    replay = shlex.split(printed.strip().replace(" \\\n", " "))[1:]
    first, second = _rendered_figures(
        monkeypatch, [original[:-4] + original[-2:], replay]
    )
    assert _figure_fingerprint(first) == _figure_fingerprint(second)


def test_class_colours_a_uniform_figure_does_not_draw_are_not_emitted():
    """`--saccade-type-color` switches the mode, so it must never carry colours
    the figure is not drawing."""
    from scanpath_studio.figures.figure_style import palette_settings

    colors = palette_settings("High contrast")["saccade_type_colors"]
    colors["regression"] = "#abcdef"  # no palette matches this set
    state = _state(figure={"saccade_type_colors": colors})
    command, unsupported = cs.cli_snippet(DEMO, state)
    assert "--saccade-type-colors" not in command
    assert "saccade_type_colors" not in unsupported


def test_two_way_class_colours_reach_the_cli_beside_the_fold(tmp_path, monkeypatch):
    """The two-way fold draws the forward and regression colours. Beside
    `--saccade-color-by-direction`, `--saccade-type-color` recolours the fold
    rather than switching to the five-way split, so those two colours have a
    flag and are not named as unsupported."""
    colors = {"regression": "#abcdef", "forward": "#123456"}
    state = _state(
        figure={
            "saccade_color_mode": "Forward / regression",
            "saccade_type_colors": colors,
        }
    )
    command, unsupported = cs.cli_snippet(
        DEMO, state, output=str(tmp_path / "fold.html")
    )
    assert "--saccade-color-mode forward-regression" in command
    assert "--saccade-type-colors 'regression=#abcdef'" in command
    assert "saccade_type_colors" not in unsupported
    seen: dict = {}
    real = api.plot_scanpath

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "plot_scanpath", spy)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **kwargs: path)
    words, fixations = api.load_sample_data(names="canonical")
    row = api.list_trials(words, fixations).iloc[0]
    argv = shlex.split(command.replace(" \\\n", " "))[1:]
    argv[argv.index("-p") + 1] = str(row["participant_id"])
    argv[argv.index("-t") + 1] = str(row["trial_id"])
    cli.main(argv)
    assert seen["saccade_color_mode"] == "Forward / regression"
    for name, color in colors.items():
        assert seen["saccade_type_colors"][name] == color


def test_a_stock_figure_names_no_palette():
    command, _ = cs.cli_snippet(DEMO, _state())
    assert "--palette" not in command
    by_type = _state(figure={"saccade_color_mode": "By type"})
    assert "--palette" not in cs.cli_snippet(DEMO, by_type)[0]


# ---------------------------------------------------------------------------
# The Share subtab's block
# ---------------------------------------------------------------------------
def _snippet_panel_app():
    """Render the Share subtab body for the bundled demo."""
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui.url_state import _render_code_snippet_body

    _render_code_snippet_body(DEMO_CHOICE)


def _panel(**session):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_snippet_panel_app)
    for key, value in session.items():
        at.session_state[key] = value
    at.run(timeout=60)
    assert not at.exception, at.exception
    return at


def test_the_panel_says_what_to_do_before_a_figure_exists():
    at = _panel()
    copy = " ".join(element.value for element in at.caption)
    assert "Scanpath View" in copy
    assert "_snippet_code_current" not in at.session_state


def test_the_panel_writes_the_snippet_for_the_published_state():
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings={**api.figure_options("static"), "show_heatmap": True},
        participant="l7_101",
        trial="1_Adv_1",
        canvas=(2560, 1440),
    )
    at = _panel(**{cs.SNIPPET_STATE_KEY: state})
    code = at.session_state["_snippet_code_current"]
    assert "show_heatmap=True" in code.python
    assert "--show-heatmap" in code.cli
    # Python is the flavour on show by default; the CLI is one click away.
    assert at.code[0].language == "python"


@pytest.mark.parametrize(
    ("fmt", "frames", "limit", "capped"),
    [
        ("GIF", 360, None, True),
        ("GIF", 360, True, True),
        ("MP4", 360, False, False),
        ("MP4", 250, True, False),
        ("HTML", 360, True, False),
    ],
)
def test_replay_code_follows_the_selected_export_settings(fmt, frames, limit, capped):
    session = {
        cs.SNIPPET_STATE_KEY: _state("animation", replay_frames=frames),
        "anim_export_format": fmt,
        "anim_export_scale": 1.5,
    }
    if limit is not None:
        session["anim_export_limit"] = limit
    at = _panel(**session)
    code = at.session_state["_snippet_code_current"]
    path = f"scanpath.{fmt.lower()}"
    assert any(path in note.value for note in at.caption)
    assert path in code.python and path in code.cli
    assert ("scale=1.5" in code.python) == (fmt != "HTML")
    assert ("--scale 1.5" in code.cli) == (fmt != "HTML")
    assert ("frame_cap=250" in code.python) == capped
    assert ("--frame-cap 250" in code.cli) == capped


def test_the_panel_switches_flavour():
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings=api.figure_options("static"),
        participant="p1",
        trial="t1",
    )
    at = _panel(
        **{
            cs.SNIPPET_STATE_KEY: state,
            "snippet_flavor": url_state._SNIPPET_FLAVORS[1],
        }
    )
    assert at.code[0].language == "bash"
    # The citation comment and the install line lead the block so the whole
    # thing pastes into a fresh shell; the command itself follows them.
    block = at.code[0].value
    assert block.startswith(
        f"{cs.cite_comment(python=False)}\n{cs.INSTALL_COMMAND}\n\n"
    )
    assert "scanpath-studio cite" in block.splitlines()[0]
    assert block.split("\n\n", 1)[1].startswith("scanpath-studio render")


def test_the_panel_names_what_the_cli_cannot_say(monkeypatch):
    # Every option has a flag; the caption is for a future one without.
    monkeypatch.delitem(cs._CLI_EMITTERS, "fixation_color_range")
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings={
            **api.figure_options("static"),
            "fixation_color_range": (1.0, 5.0),
            "color_by": "duration_ms",
        },
        participant="p1",
        trial="t1",
    )
    at = _panel(
        **{cs.SNIPPET_STATE_KEY: state, "snippet_flavor": url_state._SNIPPET_FLAVORS[1]}
    )
    copy = " ".join(element.value for element in at.caption)
    assert "fixation_color_range" in copy


# ---------------------------------------------------------------------------
# The running app publishes the state the panel reads
# ---------------------------------------------------------------------------
@pytest.mark.timeout(120)
def test_the_running_app_publishes_the_figure_it_drew():
    """The seam, end to end: the render path writes what the panel reads.

    The unit tests above would all pass on a `_publish_snippet_state` that is
    never called, which is the failure mode worth pinning."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.run(timeout=90)
    assert not at.exception, at.exception

    state = at.session_state[cs.SNIPPET_STATE_KEY]
    assert isinstance(state, cs.ViewRequest)
    assert state.mode.builder == "static"
    assert state.participant and state.trial
    assert state.canvas and state.canvas[0] > 0
    # The published settings are the builder's own vocabulary, not the rail's.
    assert set(state.settings) >= {"show_word_boxes", "show_heatmap", "color_by"}

    # And they round-trip into a snippet naming that trial.
    code = cs.reproduction_code(cs.SnippetSource(kind=cs.SOURCE_SYNTHETIC), state)
    assert state.participant in code.python
    assert "load_synthetic_data()" in code.python


@pytest.mark.timeout(120)
def test_the_app_tracks_a_layer_the_user_turns_off():
    """A rail toggle has to reach the snippet, or it quotes a stale figure."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.run(timeout=90)
    assert not at.exception, at.exception
    before = at.session_state[cs.SNIPPET_STATE_KEY].settings["show_saccades"]

    at.session_state["global_show_saccades"] = not before
    at.run(timeout=90)
    assert not at.exception, at.exception
    assert at.session_state[cs.SNIPPET_STATE_KEY].settings["show_saccades"] != before


@pytest.mark.timeout(240)
def test_the_published_title_is_the_one_the_figure_actually_carries():
    """The snippet's `title=` has to be the figure's own text, not a re-render.

    `_publish_snippet_state` runs above the three render branches, and they do
    not render the pattern against the same context: the static branch passes
    the trial's `combo_row`, the **animation** branch passes none. So a
    combo-derived placeholder like `{difficulty_level}` resolves in the hoisted
    pair and is blank on the animated figure — a snippet quoting a title the
    figure does not carry. `_amend_snippet_title_caption` is the only thing
    that closes that gap, which is what makes this test discriminating: it
    fails if the amend is removed."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["global_show_title"] = True
    at.session_state["global_title_pattern"] = "{participant_id}|{trial_index}"
    at.run(timeout=200)
    assert not at.exception, at.exception
    static = at.session_state[cs.SNIPPET_STATE_KEY]
    assert static.mode.builder == "static"
    resolved = static.title.rpartition("|")[2]
    assert resolved, "the demo's combo row should resolve {trial_index}"

    # Same trial, animated: no combo_row reaches the pattern, so the figure's
    # own title drops that half — and the published one must drop it too.
    at.session_state["single_animate"] = True
    at.run(timeout=200)
    assert not at.exception, at.exception
    state = at.session_state[cs.SNIPPET_STATE_KEY]
    assert state.mode.builder == "animation"
    assert state.title.rpartition("|")[2] != resolved, (
        f"published title still carries the static branch's context: {state.title!r}"
    )
    # And it reaches both flavours rather than stopping at the dataclass.
    code = cs.reproduction_code(cs.SnippetSource(kind=cs.SOURCE_DEMO), state)
    assert state.title in code.python and state.title in code.cli


@pytest.mark.timeout(180)
def test_turning_the_title_off_clears_the_published_one():
    """The amend runs above `_apply_title_caption`'s empty-pair early return,
    so a branch that renders no title clears the hoisted one rather than
    leaving a stale string in the snippet."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.session_state["global_show_title"] = True
    at.session_state["global_title_pattern"] = "{participant_id}"
    at.run(timeout=150)
    assert not at.exception, at.exception
    assert at.session_state[cs.SNIPPET_STATE_KEY].title

    at.session_state["global_show_title"] = False
    at.run(timeout=150)
    assert not at.exception, at.exception
    assert at.session_state[cs.SNIPPET_STATE_KEY].title == ""


#: Options no published state can carry, with the reason. `words_b` /
#: `fixations_b` are *frames* — a snippet quotes B's identity and a caveat
#: points at the `words_b=` seam, because a DataFrame repr means nothing in
#: another process.
_UNPUBLISHABLE = {"words_b", "fixations_b"}


@pytest.mark.timeout(300)
@pytest.mark.parametrize(
    ("label", "session"),
    [
        ("static", {}),
        ("animation", {"single_animate": True}),
        ("comparison", {"single_compare_toggle": True}),
    ],
)
def test_the_app_publishes_every_option_its_builder_accepts(label, session):
    """`figure_kwargs` skips any key the published dict never carried.

    That skip is silent, so an option the app applies *after* the publish —
    the comparison's per-scanpath `style_a` / `style_b` / `show_legend`, the
    animation's frame budget — would reproduce at its default: a Compare
    figure hand-coloured in the rail would come back in the stock palette. Each
    branch amends the published settings with the ones it actually built
    from; this pins that they stay complete."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP_SCRIPT)
    for key, value in session.items():
        at.session_state[key] = value
    at.run(timeout=250)
    assert not at.exception, at.exception

    state = at.session_state[cs.SNIPPET_STATE_KEY]
    assert state.mode.builder == label
    missing = (
        set(api.figure_options(state.mode.builder))
        - set(state.settings)
        - cs._DERIVED_SETTINGS
        - _UNPUBLISHABLE
    )
    assert not missing, f"{label} figure reproduces these at their default: {missing}"


# ---------------------------------------------------------------------------
# The app's source → the snippet's loader
# ---------------------------------------------------------------------------
def _source_app(**session):
    """Resolve `_snippet_source` for a data choice inside a script run."""
    import streamlit as st

    from scanpath_studio.ui.url_state import _snippet_source

    st.session_state["_resolved_source"] = _snippet_source(
        st.session_state["_data_choice"]
    )


def _resolve_source(data_choice: str, **session) -> cs.SnippetSource:
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_source_app)
    at.session_state["_data_choice"] = data_choice
    for key, value in session.items():
        at.session_state[key] = value
    at.run(timeout=60)
    assert not at.exception, at.exception
    return at.session_state["_resolved_source"]


def test_the_bundled_demo_maps_to_the_demo_loader():
    from scanpath_studio.shared.constants import DEMO_CHOICE

    assert _resolve_source(DEMO_CHOICE).kind == cs.SOURCE_DEMO


def test_an_uploaded_dataset_maps_to_the_unnameable_source():
    source = _resolve_source("Some dataset I uploaded")
    assert source.kind == cs.SOURCE_UNKNOWN
    assert source.note == cs.UNKNOWN_SOURCE_NOTE


def test_a_onestop_regime_carries_its_regime_and_every_part():
    """The dataset is the regime, whatever the session's leftover keys."""
    from scanpath_studio.dataio import onestop
    from scanpath_studio.shared.constants import ONESTOP_REGIME_CHOICES

    source = _resolve_source(
        ONESTOP_REGIME_CHOICES["repeated"],
        onestop_regime="ordinary",
        onestop_parts=["Title"],
        onestop_public_dir="/data/OneStop",
    )
    assert source.kind == cs.SOURCE_ONESTOP
    assert source.options["regime"] == "repeated"
    assert source.options["parts"] == onestop.onestop_regime_parts("repeated")
    assert source.options["root"] == "/data/OneStop"


def test_the_onestop_server_bundle_says_which_loader_it_is_not():
    from scanpath_studio.shared.constants import ONESTOP_CHOICE

    source = _resolve_source(ONESTOP_CHOICE)
    assert source.options["variant"] == "lacclab"
    assert "OneStop (local export)" in source.note


def test_a_shared_deployment_never_quotes_the_servers_data_path(monkeypatch):
    """On a hosted app the path box isn't the user's, so the snippet must
    not hand every visitor the server's layout."""
    from scanpath_studio.shared.constants import ONESTOP_REGIME_CHOICES

    monkeypatch.setenv("SCANPATH_LOCAL_FS", "0")
    source = _resolve_source(
        ONESTOP_REGIME_CHOICES["ordinary"], onestop_public_dir="/srv/private/onestop"
    )
    assert "/srv/private" not in source.options["root"]
    assert "/srv/private" not in cs.reproduction_code(source, _state()).python


# ---------------------------------------------------------------------------
# What a copied command must not do
# ---------------------------------------------------------------------------
def test_the_drift_command_carries_the_variable_its_flags_need():
    """Both flags are gated behind SCANPATH_EXPERIMENTAL=1.

    Gating the *emission* on that variable would be no check at all — the
    settings collector already forces `align_algorithm` to "Off" unless it is
    open, so a state carrying a correction can only have come from a process
    where it was set. The command is pasted into another terminal, so it has to
    carry the variable with it or die on `unrecognized arguments` there."""
    state = _state(drift_correction="warp", drift_connectors=True)
    command, unsupported = cs.cli_snippet(DEMO, state)
    assert command.startswith("SCANPATH_EXPERIMENTAL=1 scanpath-studio render")
    assert "--drift-correction warp" in command and "--drift-connectors" in command
    assert "drift_correction" not in unsupported
    # And a figure with no correction is a plain command.
    assert not cs.cli_snippet(DEMO, _state())[0].startswith("SCANPATH_EXPERIMENTAL")


def test_a_comparison_snippet_spells_the_algorithm_the_way_its_builder_reads_it():
    """The rail spells it "Warp"; `compare_scanpaths` hands the string straight
    to `alignment.correct`, which only knows "warp" — so an un-lowered snippet
    raises on its first line. The CLI validator lowercases too."""
    state = _state(
        kind="comparison",
        drift_correction="Warp",
        compare=cs.Comparison(b=ComparedReading(participant="p2", trial="t2")),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "drift_correction='warp'" in code.python
    assert "--drift-correction warp" in code.cli
    # Connectors are the static builder's alone, on *both* flavours.
    assert "--drift-connectors" not in code.cli


def test_the_animation_frame_budget_reaches_the_command():
    """Both are real `render` flags, so reporting them unsupported would be a
    false warning *and* a command that renders a different animation."""
    state = _state(
        kind="animation", figure={"anim_grid_step_ms": 40, "anim_max_frames": 100}
    )
    code = cs.reproduction_code(DEMO, state)
    assert "--anim-grid-step-ms 40" in code.cli
    assert "--anim-max-frames 100" in code.cli
    assert not {"anim_grid_step_ms", "anim_max_frames"} & set(code.cli_unsupported)


def test_a_comparison_keeps_the_illustration_override_in_both_forms():
    state = _state(
        kind="comparison",
        illustration_label="hide",
        compare=cs.Comparison(b=ComparedReading(participant="p2", trial="t2")),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "--illustration-label hide" in code.cli
    assert "illustration_label='hide'" in code.python

    labeled = _state(
        kind="comparison",
        compare=state.compare,
        illustration_label="show",
        figure={"illustration_text": "Class example"},
    )
    visible = cs.reproduction_code(DEMO, labeled)
    assert "--illustration-text 'Class example'" in visible.cli
    assert "illustration_text='Class example'" in visible.python


@pytest.mark.parametrize("kind", ["comparison", "animation"])
def test_each_scanpaths_screen_is_named_in_both_forms(kind):
    """A multipart comparison draws one screen per scanpath, each from its own
    navigator, so the recipe names both — never a caveat to slice by hand."""
    state = _state(
        kind=kind,
        screen="s2",
        compare=cs.Comparison(
            b=ComparedReading(participant="p2", trial="t2", screen="q1")
        ),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "screen='s2'" in code.python and "screen_b='q1'" in code.python
    command = _one_line(code.cli)
    assert "--screen s2" in command and "--compare-screen q1" in command
    assert not any("extract_part" in note for note in code.caveats)


def test_render_parses_option_like_ids_for_both_readings_and_screens():
    state = cs.ViewRequest(
        mode=Mode.COMPARISON,
        participant="-reader",
        trial="--animate",
        screen="-page",
        compare=cs.Comparison(
            b=ComparedReading(participant="--reader", trial="-trial", screen="--page")
        ),
    )
    command, _ = cs.cli_snippet(DEMO, state)
    args = cli._render_parser().parse_args(shlex.split(_one_line(command))[2:])
    assert (args.participant, args.trial, args.screen) == (
        "-reader",
        "--animate",
        "-page",
    )
    assert (args.compare_participant, args.compare_trial, args.compare_screen) == (
        "--reader",
        "-trial",
        "--page",
    )


def test_the_raster_geometry_reaches_both_flavours():
    """A translated invocation has to write the same-sized file, not just the
    same picture."""
    code = cs.reproduction_code(
        DEMO, _state(), save_kwargs={"width": 1600, "scale": 3.0}
    )
    assert "width=1600" in code.python and "scale=3.0" in code.python
    assert "--width 1600" in code.cli and "--scale 3" in code.cli


def test_a_dual_animation_names_scanpath_b_in_both_forms():
    """Animate + Compare is one figure with two readings, so `kind` is
    "animation" and B rides in `compare`. `animate_scanpath` takes the
    `trial_b=` pair `compare_scanpaths` takes, so the Python form names B too
    instead of replaying A alone."""
    state = _state(
        kind="animation",
        compare=cs.Comparison(b=ComparedReading(participant="p2", trial="t2")),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "trial_b=('p2', 't2')" in code.python
    assert "--compare-participant p2 --compare-trial t2" in _one_line(code.cli)
    assert not any("replays A alone" in note for note in code.caveats)


def _one_line(command: str) -> str:
    return " ".join(command.replace(" \\\n", " ").split())


@pytest.mark.parametrize("kind", ["comparison", "animation"])
def test_a_second_datasets_b_is_named_in_its_own_tables(kind):
    """Both halves load B's tables and name B in them. `--compare-participant` alone
    would look B's reader up in A's corpus — an error, or somebody else's
    reading where the ids collide."""
    state = _state(
        kind=kind,
        compare=cs.Comparison(
            b=ComparedReading(participant="p2", trial="t2", dataset="PoTeC")
        ),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "sps.load_scanpath_data(\n    'B_WORDS',\n    'B_FIXATIONS',\n)" in (
        code.python
    )
    for keyword in ("words_b=words_b", "fixations_b=fixations_b", "dataset_b='PoTeC'"):
        assert keyword in code.python, keyword
    assert "('p2', 't2')" in code.python
    cli_line = _one_line(code.cli)
    assert "--compare-participant p2 --compare-trial t2" in cli_line
    assert "--compare-words B_WORDS" in cli_line
    assert "--compare-fixations B_FIXATIONS --compare-dataset-name PoTeC" in cli_line
    # No screen stated, so neither half invents one.
    assert "setup_b" not in code.python and "--canvas-b" not in cli_line
    notes = " ".join(code.caveats)
    assert "`B_WORDS` / `B_FIXATIONS`" in notes
    assert "replays A alone" not in notes


def test_a_same_dataset_b_loads_nothing_extra():
    for kind in ("comparison", "animation"):
        code = cs.reproduction_code(
            DEMO,
            _state(
                kind=kind,
                compare=cs.Comparison(b=ComparedReading(participant="p2", trial="t2")),
            ),
        )
        assert "words_b" not in code.python, kind
        assert "--compare-words" not in code.cli, kind


@pytest.mark.parametrize("kind", ["comparison", "animation"])
def test_a_known_screen_for_b_is_stated_in_both_halves(kind):
    state = _state(
        kind=kind,
        canvas=(2560, 1440),
        compare=cs.Comparison(
            b=ComparedReading(
                participant="p2", trial="t2", dataset="PoTeC", canvas=(1680, 1050)
            )
        ),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "setup_b = sps.SetupSnapshot(" in code.python
    assert "from scanpath_studio" not in code.python
    assert "canvas_width=1680" in code.python and "setup_b=setup_b" in code.python
    assert "--canvas-b 1680x1050" in _one_line(code.cli)
    # The co-animation note asks for B's screen only while it is unknown.
    assert not any("setup_b=" in note for note in code.caveats)


@pytest.mark.parametrize("kind", ["comparison", "animation"])
@pytest.mark.parametrize("assumed", ["A", "B"])
def test_share_keeps_the_meco_screen_warning_and_respects_overrides(
    kind, assumed, monkeypatch, caplog, demo_trial
):
    import pandas as pd
    import streamlit as st

    import scanpath_studio as sps
    from scanpath_studio.dataio.meco import MECO
    from scanpath_studio.shared.constants import DATASET_SETUP_OVERRIDES_KEY
    from scanpath_studio.ui import data_source, tabs

    # One wave has a saved, confirmed screen. The other uses the same size
    # as a default. Only the unconfirmed side should trigger a warning.
    a, b = MECO.datasets
    confirmed = sps.SetupSnapshot.from_canvas(MECO.screen)
    monkeypatch.setattr(
        st,
        "session_state",
        {
            "data_source_choice": a.choice,
            DATASET_SETUP_OVERRIDES_KEY: {
                (b if assumed == "A" else a).choice: confirmed.to_dict()
            },
        },
    )
    words, fixations, participant, trial = demo_trial
    monkeypatch.setattr(sps, "load_meco", lambda *args, **kwargs: (words, fixations))
    meta = {
        "raw_participant": participant,
        "trial": trial,
        "dataset": b.choice,
        "setup": data_source.snapshot_for(b.choice, words, fixations),
    }
    extras = [
        {
            **meta,
            "letter": letter,
            "raw_participant": row.participant_id,
            "trial": row.trial_id,
        }
        for letter, row in zip(
            "CD", api.list_trials(words, fixations).iloc[1:3].itertuples(), strict=True
        )
    ]
    comparison = tabs._snippet_compare_target(
        meta,
        extras,
        {},
        tabs._SnippetCompareView(
            None, "overlay", "both", False, pd.DataFrame(), False, None
        ),
    )
    state = _state(
        kind=kind,
        participant=participant,
        trial=trial,
        canvas=MECO.screen,
        compare=comparison,
    )
    code = cs.reproduction_code(
        cs.SnippetSource("meco", options={"root": "MECO"}), state, output=""
    )
    exec(compile(code.python, "<snippet>", "exec"), {})  # noqa: S102
    expected = "A" if assumed == "A" else "BCD"
    for letter in "ABCD":
        warning = f"Scanpath {letter}'s dataset does not confirm"
        assert (warning in caplog.text) == (letter in expected)
    assert any(f"assumed for {', '.join(expected)}." in note for note in code.caveats)
    assert "--canvas-b 1920x1080" in _one_line(code.cli)
    assert ("--canvas 1920x1080" in _one_line(code.cli)) == (assumed != "A")


@pytest.mark.parametrize("kind", ["comparison", "animation"])
def test_render_accepts_a_second_datasets_command_line(kind, capsys):
    """Parse the emitted command with `render`'s own parser, B-side options and
    all — `--compare-stimulus`, the labels and the legend are refused without
    `--compare-participant`, which the second dataset's flags ride beside."""
    state = _state(
        kind=kind,
        canvas=(2560, 1440),
        figure={"show_legend": False} if kind == "animation" else {},
        compare=cs.Comparison(
            b=ComparedReading(
                participant="p2", trial="t2", dataset="PoTeC", canvas=(1680, 1050)
            ),
            compare_stimulus="b",
            labels=("Reader A", "Reader B"),
        ),
    )
    if kind == "animation":
        state.settings.update(
            compare_stimulus="b", label_a="Reader A", label_b="Reader B"
        )
    command = cs.reproduction_code(DEMO, state, explicit=True).cli
    argv = shlex.split(command.replace(" \\\n", " "))[2:]
    args = cli._render_parser().parse_args(argv)
    assert cli._comparison_ids(args) == ("p2", "t2")
    assert args.compare_words == ["B_WORDS"]
    assert args.compare_fixations == ["B_FIXATIONS"]
    assert args.compare_dataset_name == "PoTeC"
    assert args.compare_canvas == "1680x1050"
    assert args.compare_stimulus == "b"
    assert (args.label_a, args.label_b) == ("Reader A", "Reader B")
    if kind == "animation":
        assert args.animate and args.show_legend is False


@pytest.fixture()
def second_dataset_tables():
    """The bundled demo's own tables, loaded as though they were B's corpus."""
    from pathlib import Path

    sample = Path(cs.__file__).parents[1] / "sample_data"
    return str(sample / "ia.parquet"), str(sample / "fixations.parquet")


@pytest.mark.parametrize("kind", ["comparison", "animation"])
def test_both_halves_of_a_second_datasets_snippet_draw_one_figure(
    kind, demo_trial, second_dataset_tables, tmp_path, monkeypatch
):
    """Point the placeholders at a real second dataset and run both recipes:
    they draw the same figure, with B read from B's tables."""
    words, fixations, participant, trial = demo_trial
    combos = api.list_trials(words, fixations)
    other = combos[combos["trial_id"] != trial].iloc[0]
    b_words, b_fixations = second_dataset_tables
    state = cs.ViewRequest(
        mode=Mode.from_builder(kind, second_reading=True),
        settings=api.figure_options(kind),
        participant=participant,
        trial=trial,
        canvas=(2560, 1440),
        compare=cs.Comparison(
            b=ComparedReading(
                participant=str(other["participant_id"]),
                trial=str(other["trial_id"]),
                dataset="Copy",
                canvas=(2560, 1440),
            ),
            layout="side_by_side",
        ),
    )
    output = str(tmp_path / "figure.html")
    code = cs.reproduction_code(DEMO, state, output=output)
    figures: list = []
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **_: figures.append(fig))
    python = code.python.replace("'B_WORDS'", repr(b_words)).replace(
        "'B_FIXATIONS'", repr(b_fixations)
    )
    exec(compile(python, "<snippet>", "exec"), {})  # noqa: S102
    swap = {"B_WORDS": b_words, "B_FIXATIONS": b_fixations}
    argv = [swap.get(t, t) for t in shlex.split(code.cli.replace(" \\\n", " "))]
    cli.main(argv[1:])
    python_fig, cli_fig = figures
    assert _figure_fingerprint(python_fig) == _figure_fingerprint(cli_fig)
    if kind == "comparison":
        # B is the second dataset's reader: its trace names that dataset.
        assert any("Copy" in str(trace.name) for trace in cli_fig.data)


def test_print_code_names_the_second_dataset_it_was_given(
    demo_trial, second_dataset_tables, tmp_path, capsys
):
    """`render --print-code` knows B's tables and screen, so its recipe loads
    them rather than the placeholders."""
    _words, _fixations, participant, trial = demo_trial
    b_words, b_fixations = second_dataset_tables
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            participant,
            "-t",
            trial,
            "--compare-participant",
            participant,
            "--compare-trial",
            trial,
            "--compare-words",
            b_words,
            "--compare-fixations",
            b_fixations,
            "--compare-canvas",
            "2560x1440",
            "--compare-layout",
            "side-by-side",
            "--print-code",
            "both",
            "-o",
            str(tmp_path / "cmp.html"),
        ]
    )
    printed = capsys.readouterr().out
    assert "B_WORDS" not in printed and "B_FIXATIONS" not in printed
    assert f"--compare-words {b_words}" in _one_line(printed)
    assert repr(b_fixations) in printed
    assert "--canvas-b 2560x1440" in _one_line(printed)
    assert "canvas_width=2560" in printed


@pytest.fixture()
def hand_mapped_second_dataset(tmp_path):
    """The bundled demo's tables with every mapped column renamed past
    auto-detection, and the mappings that read them: a B uploaded and mapped by
    hand in the app."""
    from pathlib import Path

    import pandas as pd

    sample = Path(cs.__file__).parents[1] / "sample_data"
    paths, schemas = [], {}
    for name, infer, option in (
        ("ia", infer_word_schema, "word_schema"),
        ("fixations", infer_fixation_schema, "fixation_schema"),
    ):
        frame = pd.read_parquet(sample / f"{name}.parquet")
        mapped = {field: column for field, column in infer(frame).items() if column}
        opaque = {column: f"col{i}" for i, column in enumerate(mapped.values())}
        path = tmp_path / f"b_{name}.parquet"
        frame.rename(columns=opaque).to_parquet(path)
        paths.append(str(path))
        schemas[option] = {field: opaque[column] for field, column in mapped.items()}
    return paths[0], paths[1], schemas


@pytest.mark.parametrize("kind", ["comparison", "animation"])
def test_a_hand_mapped_second_dataset_reproduces_from_both_halves(
    kind, demo_trial, hand_mapped_second_dataset, tmp_path, monkeypatch
):
    """B's files load only with the mapping the app read them with, so both
    recipes carry it (``word_schema=`` / ``--compare-word-schema``) and draw
    the figure B's own corpus draws."""
    words, fixations, participant, trial = demo_trial
    b_words, b_fixations, schemas = hand_mapped_second_dataset
    with pytest.raises(api.SchemaError):
        api.load_scanpath_data(b_words, b_fixations)
    combos = api.list_trials(words, fixations)
    other = combos[combos["trial_id"] != trial].iloc[0]
    reader_b = (str(other["participant_id"]), str(other["trial_id"]))
    state = cs.ViewRequest(
        mode=Mode.from_builder(kind, second_reading=True),
        settings=api.figure_options(kind),
        participant=participant,
        trial=trial,
        canvas=(2560, 1440),
        compare=cs.Comparison(
            b=ComparedReading(
                participant=reader_b[0],
                trial=reader_b[1],
                dataset="Pilot",
                canvas=(2560, 1440),
                files=ReadingFiles(schemas=schemas),
            ),
            layout="side_by_side",
        ),
    )
    code = cs.reproduction_code(DEMO, state, output=str(tmp_path / "figure.html"))
    figures: list = []
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **_: figures.append(fig))
    python = code.python.replace("'B_WORDS'", repr(b_words)).replace(
        "'B_FIXATIONS'", repr(b_fixations)
    )
    exec(compile(python, "<snippet>", "exec"), {})  # noqa: S102
    swap = {"B_WORDS": b_words, "B_FIXATIONS": b_fixations}
    argv = [swap.get(t, t) for t in shlex.split(code.cli.replace(" \\\n", " "))]
    cli.main(argv[1:])
    python_fig, cli_fig = figures
    assert _figure_fingerprint(python_fig) == _figure_fingerprint(cli_fig)
    # B is the reading its renamed copy holds, read under its own mapping.
    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot

    words_b, fixations_b = api.load_scanpath_data(
        b_words, b_fixations, **schemas, names="canonical"
    )
    common = {
        "words_b": words_b,
        "fixations_b": fixations_b,
        "dataset_b": "Pilot",
        "setup_b": SetupSnapshot(
            canvas_width=2560,
            canvas_height=1440,
            screen_provenance=Provenance.MEASURED,
        ),
        "canvas_size": (2560, 1440),
    }
    expected = (
        api.compare_scanpaths(
            words,
            fixations,
            (participant, trial),
            reader_b,
            layout="side_by_side",
            **common,
        )
        if kind == "comparison"
        else api.animate_scanpath(
            words, fixations, participant, trial, trial_b=reader_b, **common
        )
    )
    assert _figure_fingerprint(cli_fig) == _figure_fingerprint(expected)


def test_print_code_carries_bs_mappings(
    demo_trial, hand_mapped_second_dataset, tmp_path, capsys
):
    """`render` reads B's files with ``--compare-word-schema`` /
    ``--compare-fixation-schema``, and the recipe it prints passes the same mappings
    on."""
    _words, _fixations, participant, trial = demo_trial
    b_words, b_fixations, schemas = hand_mapped_second_dataset
    word_schema = json.dumps(schemas["word_schema"], separators=(",", ":"))
    fixation_schema = json.dumps(schemas["fixation_schema"], separators=(",", ":"))
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            participant,
            "-t",
            trial,
            "--compare-participant",
            participant,
            "--compare-trial",
            trial,
            "--compare-words",
            b_words,
            "--compare-word-schema",
            word_schema,
            "--compare-fixations",
            b_fixations,
            "--compare-fixation-schema",
            fixation_schema,
            "--compare-layout",
            "side-by-side",
            "--print-code",
            "both",
            "-o",
            str(tmp_path / "cmp.html"),
        ]
    )
    printed = _one_line(capsys.readouterr().out)
    assert f"--compare-word-schema {shlex.quote(word_schema)}" in printed
    assert f"--compare-fixation-schema {shlex.quote(fixation_schema)}" in printed
    assert "word_schema={" in printed and "fixation_schema={" in printed


@pytest.mark.parametrize(
    ("flag", "table"),
    [
        ("--compare-word-schema", "--compare-words"),
        ("--compare-fixation-schema", "--compare-fixations"),
        ("--compare-raw-gaze-schema", "--compare-raw-gaze"),
    ],
)
def test_a_mapping_for_b_needs_bs_table(flag, table, demo_trial, tmp_path):
    _words, _fixations, participant, trial = demo_trial
    with pytest.raises(SystemExit, match=f"{flag} maps the {table} table"):
        cli.main(
            [
                "render",
                "--sample",
                "-p",
                participant,
                "-t",
                trial,
                "--compare-participant",
                participant,
                "--compare-trial",
                trial,
                flag,
                '{"x": "X"}',
                "-o",
                str(tmp_path / "cmp.png"),
            ]
        )


def test_bs_raw_gaze_mapping_reaches_both_halves():
    state = _state(
        kind="comparison",
        figure={"show_raw_gaze": True},
        compare=cs.Comparison(
            b=ComparedReading(
                participant="p2",
                trial="t2",
                dataset="Pilot",
                files=ReadingFiles(
                    raw_gaze=("b_gaze.csv",),
                    schemas={"raw_gaze_schema": {"x": "gx", "y": "gy"}},
                ),
            )
        ),
    )
    code = cs.reproduction_code(DEMO, state)
    assert (
        "raw_gaze_b = sps.load_raw_gaze('b_gaze.csv', "
        "raw_gaze_schema={'x': 'gx', 'y': 'gy'})"
    ) in code.python
    assert (
        "--compare-raw-gaze b_gaze.csv --compare-raw-gaze-schema "
        """'{"x":"gx","y":"gy"}'"""
    ) in _one_line(code.cli)


def test_figure_code_takes_bs_tables_and_mappings():
    out = _one_line(
        api.figure_code(
            kind="comparison",
            participant="p1",
            trial="t1",
            compare=("p2", "t2"),
            compare_dataset="Pilot",
            compare_source_options={
                "words": "b_words.csv",
                "fixations": ["b_fix_1.csv", "b_fix_2.csv"],
                "word_schema": {"participant": "Reader"},
            },
            flavor="both",
        )
    )
    assert "B_WORDS" not in out and "B_FIXATIONS" not in out
    assert "'b_words.csv'" in out and "['b_fix_1.csv', 'b_fix_2.csv']" in out
    assert "word_schema={ 'participant': 'Reader', }" in out
    assert "--compare-words b_words.csv" in out
    assert """--compare-word-schema '{"participant":"Reader"}'""" in out
    assert "--compare-fixations b_fix_1.csv b_fix_2.csv" in out


@pytest.mark.timeout(300)
def test_the_app_publishes_an_uploaded_bs_mapping():
    """Compare B from an upload mapped by hand: the figure's snippet state
    carries B's mapping, as written in B's own files, so Share → Code reads B's
    files as the app did."""
    import pandas as pd
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.shared.session_keys import COMPARE_SOURCE_STATE_KEY

    words, fixations = api.build_authored_scanpath("Read this short line")
    schemas = {
        "words": {"participant": "Reader", "trial": "Item"},
        "fixations": {"participant": "Reader", "x": "Gaze X"},
    }
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["_datasets"] = {
        "Pilot": {
            "words": words.assign(participant_id="reader", trial_id="t1"),
            "fixations": fixations.assign(participant_id="reader", trial_id="t1"),
            "raw_gaze": pd.DataFrame(),
            "filter_fields": [],
            "composite_trial_columns": [],
            "source_recipe": {
                "schemas": schemas,
                "steps": ["aggregate_char_boxes"],
                "derived": ["session"],
            },
        }
    }
    at.session_state["single_compare_toggle"] = True
    at.session_state[COMPARE_SOURCE_STATE_KEY] = "Pilot"
    at.run()
    assert not at.exception, at.exception
    state = at.session_state[cs.SNIPPET_STATE_KEY]
    assert state.mode.builder == "comparison" and state.compare.b.dataset == "Pilot"
    assert state.compare.b.files.schemas == {
        "word_schema": schemas["words"],
        "fixation_schema": schemas["fixations"],
    }
    code = cs.reproduction_code(DEMO, state)
    cli_line = _one_line(code.cli)
    assert """--compare-word-schema '{"participant":"Reader","trial":"Item"}'""" in (
        cli_line
    )
    # What B's add did that its mapping can't repeat is said, as it is for A.
    note = next(n for n in code.caveats if "second dataset" in n)
    assert "About `Pilot`:" in note
    assert cs.UPLOAD_STEP_NOTES["aggregate_char_boxes"] in note
    assert "`session`, made from the file names" in note


def test_a_session_set_b_says_how_to_load_it(monkeypatch):
    """B's recipe loads two tables, which a session set is not."""
    import streamlit as st

    monkeypatch.setattr(
        st,
        "session_state",
        {"_datasets": {"Set": {"source_recipe": {"multipleye": {"root": None}}}}},
    )
    files = url_state.second_dataset_load("Set")
    assert files.schemas == {}
    assert "MultiplEYE session set" in files.caveats[0]
    assert url_state.second_dataset_load("Nothing stored") == ReadingFiles()


def _across_datasets(kind: str, **choices: str) -> cs.ViewRequest:
    """A comparison whose readings each come from the dataset ``choices``
    names, loaded as Share → Code loads them."""
    readings = [
        ComparedReading(
            participant="reader",
            trial="t1",
            dataset=choice,
            canvas=(1024, 768),
            slot=slot,
            files=url_state.second_dataset_load(choice, letter=letter.upper()),
        )
        for slot, (letter, choice) in enumerate(choices.items(), start=1)
    ]
    return _state(
        kind,
        participant="reader",
        canvas=(1024, 768),
        compare=cs.Comparison(b=readings[0], extras=tuple(readings[1:])),
    )


@pytest.mark.parametrize("kind", ["comparison", "animation"])
@pytest.mark.parametrize(
    "dataset",
    [
        pytest.param(dataset, id=dataset.short)
        for corpus in CORPORA
        for dataset in corpus.datasets
    ],
)
def test_a_comparison_across_public_datasets_runs_unedited(monkeypatch, kind, dataset):
    """B's and C's public datasets are read by their own loaders, called as
    A's would be, so the Python code has nothing to fill in."""
    import scanpath_studio as sps

    monkeypatch.setattr(url_state.st, "session_state", {})
    words, fixations = api.build_authored_scanpath("Read this short line")
    tables = [
        frame.assign(participant_id="reader", trial_id="t1")
        for frame in (words, fixations)
    ]
    calls = []
    for corpus in CORPORA:
        name = f"load_{corpus.key}"
        signature = inspect.signature(getattr(sps, name))

        def load(*args, _key=corpus.key, _signature=signature, **kwargs):
            calls.append((_key, _signature.bind(*args, **kwargs).arguments))
            return tables

        monkeypatch.setattr(sps, name, load)
    drawn: list = []
    monkeypatch.setattr(api, "save_figure", lambda fig, *_a, **_k: drawn.append(fig))
    monkeypatch.setattr(sps, "save_figure", api.save_figure)

    first = CORPORA[0].datasets[0]
    code = cs.reproduction_code(
        url_state._snippet_source(first.choice),
        _across_datasets(kind, b=dataset.choice, c=first.choice),
        output="figure.html",
    )
    assert "_WORDS" not in code.python
    exec(compile(code.python, "<snippet>", "exec"), {})  # noqa: S102
    assert len(drawn) == 1
    key = next(corpus.key for corpus in CORPORA if dataset in corpus.datasets)
    assert [call[0] for call in calls][:2] == [CORPORA[0].key, key]
    loaded = calls[1][1]
    assert {name: loaded[name] for name in dataset.options} == dataset.options
    # `render` reads B, C and D from tables, so that half still names them.
    assert "--compare-words B_WORDS" in _one_line(code.cli)
    note = next(n for n in code.caveats if n.startswith("Scanpath B comes from"))
    assert (
        "The Python code calls that dataset's own loader. The command line reads it from"
        in note
    )


@pytest.mark.parametrize("choice", list(url_state._BUILTIN_SNIPPET_SOURCES))
def test_a_built_in_b_and_c_load_themselves(monkeypatch, choice):
    """The built-in datasets have loaders too, and C of the same dataset as B
    is not loaded twice."""
    monkeypatch.setattr(url_state.st, "session_state", {})
    state = _across_datasets("comparison", b=choice, c=choice)
    code = cs.reproduction_code(cs.SnippetSource(CORPORA[0].key), state)
    ast.parse(code.python)
    assert "_WORDS" not in code.python
    assert code.python.count("words_b, fixations_b = ") == 1
    assert "words_c, fixations_c" not in code.python
    assert "words=words_b, fixations=fixations_b" in code.python


def test_the_sample_datas_own_samples_are_loaded_by_name():
    """The sample data brings its raw gaze; only the command line needs a
    table of it."""
    source = cs.SOURCE_DEMO
    files = ReadingFiles(loader=source, raw_gaze=())
    state = _state(
        "comparison",
        figure={"show_raw_gaze": True},
        compare=cs.Comparison(
            b=ComparedReading("p2", "t2", dataset="Built in", files=files),
            extras=(
                ComparedReading(
                    "p3",
                    "t3",
                    dataset="Built in too",
                    slot=2,
                    files=files,
                ),
            ),
        ),
    )
    code = cs.reproduction_code(cs.SnippetSource(CORPORA[0].key), state)
    call = cs._BUNDLED_RAW_GAZE[source][0]
    assert f"raw_gaze_b = {call}" in code.python
    assert f"raw_gaze_c = {call}" in code.python
    assert "_RAW_GAZE" not in code.python.replace("'RAW_GAZE", "")
    assert "--compare-raw-gaze B_RAW_GAZE" in _one_line(code.cli)
    notes = " ".join(code.caveats)
    assert "On the command line, scanpath B's raw gaze is loaded from" in notes
    assert "On the command line, its raw gaze is loaded from `C_RAW_GAZE`" in notes


def test_bs_tables_need_a_comparison(demo_trial, tmp_path):
    """Without `--compare-participant` there is no B to load them as."""
    _words, _fixations, participant, trial = demo_trial
    with pytest.raises(SystemExit, match="--compare-words load scanpath B's"):
        cli.main(
            [
                "render",
                "--sample",
                "-p",
                participant,
                "-t",
                trial,
                "--compare-words",
                "b.csv",
                "-o",
                str(tmp_path / "a.png"),
            ]
        )


def test_render_reads_bs_raw_gaze_under_its_mapping(
    demo_trial, hand_mapped_second_dataset, tmp_path, monkeypatch
):
    """B's samples, their columns renamed past auto-detection, load with
    ``--compare-raw-gaze-schema`` and draw under B's scanpath."""
    import pandas as pd

    _words, _fixations, participant, trial = demo_trial
    from pathlib import Path

    b_words, b_fixations, schemas = hand_mapped_second_dataset
    gaze = pd.read_parquet(
        Path(cs.__file__).parents[1] / "sample_data" / "raw_gaze.parquet"
    )
    gaze = gaze[gaze["unique_trial_id"] == trial]
    mapped = {f: c for f, c in infer_raw_gaze_schema(gaze).items() if c}
    opaque = {column: f"g{i}" for i, column in enumerate(mapped.values())}
    gaze.rename(columns=opaque).to_parquet(tmp_path / "b_gaze.parquet")
    gaze_schema = {field: opaque[column] for field, column in mapped.items()}
    figures: list = []
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **_: figures.append(fig))
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            participant,
            "-t",
            trial,
            "--screen",
            "Paragraph",
            "--compare-participant",
            participant,
            "--compare-trial",
            trial,
            "--compare-screen",
            "Paragraph",
            "--compare-words",
            b_words,
            "--compare-word-schema",
            json.dumps(schemas["word_schema"]),
            "--compare-fixations",
            b_fixations,
            "--compare-fixation-schema",
            json.dumps(schemas["fixation_schema"]),
            "--compare-raw-gaze",
            str(tmp_path / "b_gaze.parquet"),
            "--compare-raw-gaze-schema",
            json.dumps(gaze_schema),
            "--compare-layout",
            "side-by-side",
            "-o",
            str(tmp_path / "cmp.html"),
        ]
    )
    (fig,) = figures
    samples = [t for t in fig.data if t.name and t.name.endswith("raw gaze")]
    # The reading spans several screens; B draws the samples of the one named.
    assert [len(t.x) for t in samples] == [int((gaze["part"] == "Paragraph").sum())]


def test_figure_code_reads_bs_options_strictly():
    with pytest.raises(ValueError, match="compare_source_options takes"):
        api.figure_code(
            kind="comparison",
            compare=("p2", "t2"),
            compare_source_options={"schema": {"x": "X"}},
        )
    # Tables alone make B a second dataset, named as render names it.
    out = _one_line(
        api.figure_code(
            kind="comparison",
            compare=("p2", "t2"),
            compare_source_options={"words": "b.csv", "fixations": "f.csv"},
            flavor="both",
        )
    )
    assert "dataset_b='Dataset B'" in out and "--compare-words b.csv" in out


def test_figure_code_loads_no_placeholder_for_as_samples_when_only_b_has_them():
    out = api.figure_code(
        kind="comparison",
        source="files",
        source_options={"words": "a.csv", "fixations": "f.csv"},
        compare=("p2", "t2"),
        compare_dataset="Pilot",
        compare_source_options={"raw_gaze": "b_gaze.csv"},
        show_raw_gaze=True,
        flavor="both",
    )
    assert "raw_gaze_b = sps.load_raw_gaze('b_gaze.csv')" in out
    assert "raw_gaze = sps.load_raw_gaze" not in out
    assert "--raw-gaze raw_gaze.csv" not in _one_line(out)
    assert "--compare-raw-gaze b_gaze.csv" in _one_line(out)


def test_figure_code_takes_bs_screen():
    out = api.figure_code(
        kind="animation",
        participant="p1",
        trial="t1",
        compare=("p2", "t2"),
        compare_dataset="PoTeC",
        compare_canvas=(1680, 1050),
        flavor="both",
    )
    assert "setup_b=setup_b" in out
    assert "--canvas-b 1680x1050" in _one_line(out)


def test_figure_code_takes_bs_screen_of_a_multipart_trial():
    out = _one_line(
        api.figure_code(
            kind="comparison",
            participant="p1",
            trial="t1",
            screen="page_2",
            compare=("p2", "t2"),
            compare_screen="page_3",
            flavor="both",
        )
    )
    assert "screen='page_2'" in out and "screen_b='page_3'" in out
    assert "--screen page_2" in out and "--compare-screen page_3" in out


def test_a_dual_animation_snippet_rebuilds_the_two_reading_replay(demo_trial):
    """Run the printed recipe: the `trial_b=` it names draws exactly the second
    reading `animate_scanpath` draws for that pair."""
    words, fixations, participant, trial = demo_trial
    combos = api.list_trials(words, fixations)
    other = combos[combos["trial_id"] != trial].iloc[0]
    trial_b = (str(other["participant_id"]), str(other["trial_id"]))
    state = cs.ViewRequest(
        mode=Mode.CO_REPLAY,
        settings=api.figure_options("animation"),
        participant=participant,
        trial=trial,
        canvas=(2560, 1440),
        compare=cs.Comparison(
            b=ComparedReading(participant=trial_b[0], trial=trial_b[1])
        ),
    )
    namespace: dict = {}
    exec(compile(cs.python_snippet(DEMO, state), "<snippet>", "exec"), namespace)  # noqa: S102
    expected = api.animate_scanpath(
        words, fixations, participant, trial, canvas_size=(2560, 1440), trial_b=trial_b
    )
    assert _figure_fingerprint(namespace["fig"]) == _figure_fingerprint(expected)


def test_the_illustration_disclosure_choice_reaches_both_snippets():
    """`illustration_reasons` is derived; the *label mode* is the rail choice.

    Without it a snippet re-derives at "auto", so a figure whose disclosure was
    forced Hide reproduces with it showing."""
    state = _state(illustration_label="hide")
    code = cs.reproduction_code(DEMO, state)
    assert "illustration_label='hide'" in code.python
    assert "--illustration-label hide" in code.cli
    # The default stays silent, like every other non-default rule here.
    assert "illustration_label" not in cs.reproduction_code(DEMO, _state()).python


def test_a_cross_dataset_comparison_says_whose_reader_b_is():
    """B's participant id belongs to *its* corpus, not the loaded one."""
    state = _state(
        kind="comparison",
        compare=cs.Comparison(
            b=ComparedReading(participant="reader_07", trial="t9", dataset="PoTeC")
        ),
    )
    notes = " ".join(cs.reproduction_code(DEMO, state).caveats)
    assert "PoTeC" in notes and "reader_07" in notes
    # A same-dataset comparison has nothing to warn about.
    same = _state(
        kind="comparison",
        compare=cs.Comparison(b=ComparedReading(participant="p2", trial="t1")),
    )
    assert not any(
        "second dataset" in n for n in cs.reproduction_code(DEMO, same).caveats
    )


def test_a_second_datasets_co_animation_note_names_its_screen_too():
    """With `dataset_b=` the co-animation checks the two screens, and a
    screen nobody states is read off that trial's data — so the note on how to
    finish the snippet names B's screen too, or following it gets the figure
    refused."""
    state = _state(
        kind="animation",
        canvas=(2560, 1440),
        compare=cs.Comparison(
            b=ComparedReading(participant="reader_07", trial="t9", dataset="PoTeC")
        ),
    )
    code = cs.reproduction_code(DEMO, state)
    assert "dataset_b='PoTeC'" in code.python
    notes = " ".join(code.caveats)
    assert "setup_b=" in notes and "--canvas-b" in notes


# ---------------------------------------------------------------------------
# A stock figure must emit nothing it was not asked for
# ---------------------------------------------------------------------------
def test_the_materialized_rail_dicts_normalize_to_the_api_defaults():
    """`controls._collect_viz_settings` always builds `fixation_flags` (four
    categories at Off) and the stock `saccade_type_colors`, while
    `api.figure_options` reports `None` for both — so unless they normalize, an
    untouched figure looks *changed* in both, and the CLI half carries a
    permanent "no flag for fixation_flags" warning about a setting nobody set."""
    from scanpath_studio.figures.figure_style import SACCADE_CLASS_COLORS
    from scanpath_studio.figures.rail_settings import snippet_settings_at_api_defaults

    stock = snippet_settings_at_api_defaults(
        {
            "fixation_flags": {
                "short": {"mode": "Off", "threshold_ms": 80.0},
                "oob": {"mode": "Off", "symbol": "x"},
            },
            "saccade_type_colors": dict(SACCADE_CLASS_COLORS),
        }
    )
    assert stock["fixation_flags"] is None
    assert stock["saccade_type_colors"] is None


def test_a_real_choice_survives_the_normalization():
    from scanpath_studio.figures.figure_style import SACCADE_CLASS_COLORS
    from scanpath_studio.figures.rail_settings import snippet_settings_at_api_defaults

    touched = snippet_settings_at_api_defaults(
        {
            "fixation_flags": {"short": {"mode": "Hide", "threshold_ms": 80.0}},
            "saccade_type_colors": {**SACCADE_CLASS_COLORS, "regression": "#000000"},
        }
    )
    assert touched["fixation_flags"]["short"]["mode"] == "Hide"
    assert touched["saccade_type_colors"]["regression"] == "#000000"


def test_a_stock_figure_writes_no_settings_at_all():
    """The whole point of "only the options you changed": the trial's identity
    and nothing else."""
    code = cs.reproduction_code(DEMO, _state())
    assert code.python.endswith(
        "fig = sps.plot_scanpath(\n"
        "    words,\n"
        "    fixations,\n"
        "    participant='p1',\n"
        "    trial='t1',\n"
        ")\n\n"
        "sps.save_figure(fig, 'scanpath.png')"
    ), code.python
    assert code.cli == "scanpath-studio render --sample -p p1 -t t1 -o scanpath.png"
    assert not code.cli_unsupported


# ---------------------------------------------------------------------------
# Fidelity: labels, caveats and derived settings
# ---------------------------------------------------------------------------
def _compare_state(**compare) -> cs.ViewRequest:
    """A comparison state with B named, plus whatever `Comparison` fields."""
    return _state(
        "comparison",
        compare=cs.Comparison(b=ComparedReading("p2", "t2"), **compare),
    )


def test_hand_set_comparison_labels_reach_both_flavours():
    """A comparison labelled in the rail reproduces with its labels.

    `compare_scanpaths` takes them as a named `labels=` parameter, so
    `figure_defaults.COMPARISON_FIGURE_PARAMS` subtracts them and the settings merge can
    never carry them. They ride `Comparison` instead, beside `layout` and
    `compare_stimulus`, which have the same shape for the same reason."""
    code = cs.reproduction_code(DEMO, _compare_state(labels=("Reader A", "Reader B")))
    assert "    labels=('Reader A', 'Reader B')," in code.python
    flat = _one_line(code.cli)
    assert "--label-a 'Reader A' --label-b 'Reader B'" in flat
    assert not code.cli_unsupported


def test_auto_labels_are_written_by_neither_flavour():
    """The default is composed by the builder from the trial ids, so quoting it
    would freeze a derived value into the recipe — even under `explicit`."""
    for explicit in (False, True):
        code = cs.reproduction_code(DEMO, _compare_state(), explicit=explicit)
        # `    labels=`, not `labels=`: under `explicit` the call also carries
        # `show_text=`, which the looser needle would match.
        assert "\n    labels=" not in code.python, explicit
        assert "--label-a" not in code.cli, explicit


def test_the_co_animations_labels_are_no_longer_cli_unsupported():
    """The two-reading animation names them `label_a` / `label_b` as loose
    keywords. One `render` flag pair serves the comparison and the
    co-animation alike, so an animation snippet neither drops them nor warns
    about them."""
    state = _state(
        "animation",
        figure={"label_a": "A", "label_b": "B"},
        compare=cs.Comparison(b=ComparedReading(participant="p2", trial="t2")),
    )
    code = cs.reproduction_code(DEMO, state)
    flat = _one_line(code.cli)
    assert "--label-a A" in flat
    assert "--label-b B" in flat
    # `render` refuses the labels without the second reading, so the command
    # names it — without it, the copied command would fail.
    assert "--compare-participant p2 --compare-trial t2" in _one_line(flat)
    assert not code.cli_unsupported


def test_a_single_replay_writes_no_second_scanpath_flags():
    """A one-reading replay still carries the A/B legend switch and the default
    labels (the builder takes them and ignores them); writing them would hand
    `render` flags it refuses without `--compare-participant`."""
    state = _state(
        "animation",
        figure={"show_legend": True, "label_a": "A", "compare_stimulus": "b"},
    )
    for explicit in (False, True):
        command = cs.reproduction_code(DEMO, state, explicit=explicit).cli
        for flag in ("--compare-legend", "--label-a", "--compare-stimulus"):
            assert flag not in command, (flag, explicit)


def test_render_takes_the_label_flags_it_is_handed():
    """The one thing that would make a copied command fail outright."""
    args = cli._render_parser().parse_args(
        [
            "--sample",
            "-p",
            "x",
            "-t",
            "y",
            "--compare-participant",
            "p2",
            "--compare-trial",
            "t2",
            "--label-a",
            "Reader A",
            "--label-b",
            "Reader B",
        ]
    )
    assert (args.label_a, args.label_b) == ("Reader A", "Reader B")


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (
            [
                "--compare-participant",
                "p2",
                "--compare-trial",
                "t2",
                "--label-a",
                "only",
            ],
            "go together",
        ),
        (
            [
                "--compare-participant",
                "p2",
                "--compare-trial",
                "t2",
                "--label-b",
                "only",
            ],
            "go together",
        ),
        (["--label-a", "a", "--label-b", "b"], "need --compare-participant"),
    ],
)
def test_a_half_given_label_pair_is_refused_rather_than_dropped(
    argv, expected, tmp_path
):
    """`compare_scanpaths` takes the labels as a pair or not at all — there is
    no way to name one side and leave the builder to compose the other."""
    base = ["--sample", "-p", "x", "-t", "y", "-o", str(tmp_path / "o.png")]
    with pytest.raises(SystemExit, match=expected):
        cli.render(base + argv)


def test_figure_code_carries_the_labels_across_the_headless_seam():
    """The fourth surface: what the app publishes, `api.figure_code` accepts."""
    for flavor, needle in (
        ("python", "labels=('Reader A', 'Reader B')"),
        ("cli", "--label-a 'Reader A'"),
    ):
        out = api.figure_code(
            kind="comparison",
            participant="p1",
            trial="t1",
            compare=("p2", "t2"),
            compare_labels=("Reader A", "Reader B"),
            flavor=flavor,
        )
        assert needle in out.replace(" \\\n ", " "), (flavor, out)


def test_figure_code_writes_the_caveats_it_used_to_throw_away():
    """`figure_code` writes the caveats, not only `cli_unsupported`, so the
    headless surface is not silent about what neither form can promise. The UI
    shows these as ⚠️ captions and `render --print-code` prints them as `Note:`
    on stderr; without them `compare_dataset=` would be inert, since the
    second-dataset note is the only thing that argument produces."""

    def notes(flavor):
        out = api.figure_code(
            kind="comparison",
            participant="p1",
            trial="t1",
            compare=("p2", "t2"),
            compare_dataset="PoTeC",
            flavor=flavor,
        )
        return [line for line in out.splitlines() if line.startswith("# Note:")]

    for flavor in ("python", "cli", "both"):
        assert any("second dataset" in line for line in notes(flavor)), flavor
    # On "both" they apply to the pair, so they are written once — two identical
    # blocks would read as two different warnings.
    assert len(notes("both")) == len(notes("python")) == 1


def test_a_figure_with_nothing_to_disclose_writes_no_notes():
    out = api.figure_code(participant="p1", trial="t1", flavor="both")
    assert "# Note:" not in out


def _amended(
    built_overrides: dict,
    kind: str = "static",
    figure: dict | None = None,
    bare: bool = False,
):
    """Run `_amend_snippet_settings` inside a Streamlit run and hand back state.

    A bare script rather than the whole app: the merge is what is under test,
    and driving `connector_y` through the real app would need the
    experimental gate and a drift-corrected trial to say anything about it."""
    from streamlit.testing.v1 import AppTest

    script = f"""
import streamlit as st
import scanpath_studio.api as api
from scanpath_studio.figures.code_snippet import SNIPPET_STATE_KEY, ViewRequest
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.plots import FigureSettings
from scanpath_studio.ui.tabs import _amend_snippet_settings

st.session_state[SNIPPET_STATE_KEY] = ViewRequest(
    mode=Mode.from_builder({kind!r}),
    settings={{}} if {bare!r} else dict(api.figure_options({kind!r})),
    participant="p1", trial="t1",
)
st.session_state[SNIPPET_STATE_KEY].settings.update({(figure or {})!r})
_amend_snippet_settings(
    FigureSettings(canvas_width=1024, canvas_height=768, base_font_size=16)
    .with_overrides(**{built_overrides!r}),
)
"""
    at = AppTest.from_string(script)
    at.run(timeout=60)
    assert not at.exception, at.exception
    return at.session_state[cs.SNIPPET_STATE_KEY]


def test_the_merge_parks_no_per_fixation_data_in_session_state():
    """`connector_y` is a builder keyword *and* a `FigureSettings` field, so it
    passes both of the merge's filters and would copy one float per fixation
    into session state on every rerun that drift correction and connectors are
    on. `_DERIVED_SETTINGS` keeps it out of the snippet's text;
    `UNPUBLISHED_SETTINGS` keeps it out of the state as well."""
    state = _amended(
        {"connector_y": tuple(float(i) for i in range(500)), "show_connectors": True}
    )
    assert "connector_y" not in state.settings
    # Only the per-fixation one is dropped: the scalar derived settings cost
    # nothing to keep, and `show_raw_gaze` is read by `state_caveats`.
    assert state.settings["show_connectors"] is True
    assert "show_raw_gaze" in state.settings


def test_a_stale_connector_y_is_swept_out_of_an_older_published_state():
    """The drop covers what the publish already carried, not only the merge —
    otherwise a state published before the layer was turned off would keep it."""
    state = _amended({"show_connectors": False}, figure={"connector_y": (1.0, 2.0)})
    assert "connector_y" not in state.settings


def test_an_animation_merge_parks_no_trial_frames_in_session_state():
    """`figure_options("animation")` lists `words_b` / `fixations_b`, and the
    merge's `name in known` clause is the only thing keeping them out of the
    published state: they are builder keywords but not `FigureSettings` fields.

    Worth stating precisely, because the guard is stricter than it looks. The
    branch hands the merge a `FigureSettings` (`settings.with_overrides(...)`),
    which has no such attribute — so dropping the clause would raise
    `AttributeError` on every two-reading animation rather than silently parking
    two trial frames in session state. Either way it is load-bearing; this pins
    the outcome rather than the failure mode."""
    seeded = {
        key: value
        for key, value in api.figure_options("animation").items()
        if key not in _UNPUBLISHABLE
    }
    state = _amended({}, kind="animation", figure=seeded, bare=True)
    assert _UNPUBLISHABLE.isdisjoint(state.settings)


@pytest.mark.timeout(600)
def test_the_running_app_publishes_the_labels_the_comparison_drew():
    """The seam for the comparison labels: every unit test above would pass on
    an amender that is never called, which is the failure mode worth pinning.

    The labels are resolved in `_render_comparison_figure`, *below*
    `_publish_snippet_state`, because the `cmp{idx}_label_pattern` renders
    against each side's own trial frames — so only the amend can carry them."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["single_compare_toggle"] = True
    at.run(timeout=250)
    assert not at.exception, at.exception
    state = at.session_state[cs.SNIPPET_STATE_KEY]
    assert state.mode.builder == "comparison"
    assert state.compare is not None and state.compare.labels, (
        "a comparison publishes the labels its figure was built with"
    )
    auto = state.compare.labels

    # A hand-set pattern overrides A's label, and has to reach the snippet
    # rather than reproducing under the auto label.
    at.session_state["cmp0_label_pattern"] = "MINE-{participant_id}"
    at.run(timeout=250)
    assert not at.exception, at.exception
    labels = at.session_state[cs.SNIPPET_STATE_KEY].compare.labels
    assert labels[0].startswith("MINE-"), labels
    assert labels[1] == auto[1], "only A was relabelled"
    # And it reaches both flavours rather than stopping at the dataclass.
    code = cs.reproduction_code(DEMO, at.session_state[cs.SNIPPET_STATE_KEY])
    assert labels[0] in code.python and labels[0] in code.cli


# ---------------------------------------------------------------------------
# A dataset added in the app: its mapping travels with the snippet
# ---------------------------------------------------------------------------
#: A lab export whose every column needs mapping by hand.
_MANUAL_WORDS = {
    "who": ["p", "p"],
    "episode": ["t", "t"],
    "item": [1, 2],
    "label": ["test", "words"],
    "horizontal": [100, 160],
    "vertical": [100, 100],
    "span": [50, 60],
    "tall": [20, 20],
}
_MANUAL_FIXATIONS = {
    "who": ["p", "p"],
    "episode": ["t", "t"],
    "horizontal": [110, 170],
    "vertical": [110, 110],
    "dwell": [100, 180],
}
_MANUAL_WORD_SCHEMA = {
    "participant": "who",
    "trial": "episode",
    "word_id": "item",
    "text": "label",
    "x": "horizontal",
    "y": "vertical",
    "width": "span",
    "height": "tall",
}
_MANUAL_FIX_SCHEMA = {
    "participant": "who",
    "trial": "episode",
    "x": "horizontal",
    "y": "vertical",
    "duration": "dwell",
}


def _manual_files(tmp_path, monkeypatch) -> None:
    """Write the manual tables under the snippet's placeholder names."""
    import pandas as pd

    pd.DataFrame(_MANUAL_WORDS).to_csv(tmp_path / "words.csv", index=False)
    pd.DataFrame(_MANUAL_FIXATIONS).to_csv(tmp_path / "fixations.csv", index=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **kwargs: path)


def _manual_store(**overrides) -> dict:
    """A stored dataset as the add screen leaves it."""
    import pandas as pd

    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.dataio.source_tables import (
        SourceTable,
        SourceTables,
        source_recipe,
    )

    words, fixations = api.load_scanpath_data(
        pd.DataFrame(_MANUAL_WORDS),
        pd.DataFrame(_MANUAL_FIXATIONS),
        word_schema=_MANUAL_WORD_SCHEMA,
        fixation_schema=_MANUAL_FIX_SCHEMA,
    )
    schemas = {
        "words": dict(_MANUAL_WORD_SCHEMA),
        "fixations": dict(_MANUAL_FIX_SCHEMA),
        "raw_gaze": None,
    }
    sources = SourceTables(
        {
            TableKind.WORDS: SourceTable(pd.DataFrame(_MANUAL_WORDS)),
            TableKind.FIXATIONS: SourceTable(pd.DataFrame(_MANUAL_FIXATIONS)),
        }
    )
    store = {
        "words": words,
        "fixations": fixations,
        "raw_gaze": pd.DataFrame(),
        "schemas": schemas,
        "source_recipe": source_recipe(sources, schemas),
    }
    store.update(overrides)
    return store


def _manual_state() -> cs.ViewRequest:
    return cs.ViewRequest(
        mode=Mode.STATIC,
        settings=api.figure_options("static"),
        participant="p",
        trial="t",
    )


def test_an_added_dataset_carries_its_manual_mapping(tmp_path, monkeypatch):
    """Share → Code carries both schemas, so a dataset mapped by hand loads
    from its own files: run against files with the manual column names, the
    snippet loads where a bare `load_scanpath_data("words.csv", "fixations.csv")`
    fails."""
    _manual_files(tmp_path, monkeypatch)
    # Without the mapping, the files cannot be read at all.
    with pytest.raises(ValueError, match="Words column mapping problems"):
        api.load_scanpath_data("words.csv", "fixations.csv")

    source = _resolve_source("Lab", _datasets={"Lab": _manual_store()})
    assert source.kind == cs.SOURCE_UPLOAD
    code = cs.reproduction_code(source, _manual_state())
    assert "word_schema={" in code.python and "fixation_schema={" in code.python
    assert "'horizontal'" in code.python and "--word-schema" in code.cli
    assert "includes the dataset's column mapping" in " ".join(code.caveats)
    namespace: dict = {}
    exec(compile(code.python, "<snippet>", "exec"), namespace)  # noqa: S102
    assert len(namespace["words"]) == 2 and len(namespace["fixations"]) == 2

    # …and so does the command: `render` exits on a table it cannot map.
    saved: list = []
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **kw: saved.append(fig))
    command = cs.cli_snippet(source, _manual_state(), output="manual.html")[0]
    cli.main(shlex.split(command.replace(" \\\n", " "))[1:])
    assert len(saved) == 1


def test_a_fixations_only_dataset_loads_only_its_fixations(tmp_path, monkeypatch):
    import pandas as pd

    _manual_files(tmp_path, monkeypatch)
    store = _manual_store(words=pd.DataFrame())
    store["source_recipe"]["schemas"]["words"] = None
    source = _resolve_source("Lab", _datasets={"Lab": store})
    code = cs.reproduction_code(source, _manual_state())
    assert "words.csv" not in code.python and "--words" not in code.cli
    assert "word_schema" not in code.python
    namespace: dict = {}
    exec(compile(code.python, "<snippet>", "exec"), namespace)  # noqa: S102
    assert namespace["words"].empty and len(namespace["fixations"]) == 2


def test_what_the_snippet_cannot_replay_is_named():
    import pandas as pd

    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.dataio.source_tables import (
        SourceTable,
        SourceTables,
        source_recipe,
    )

    words = pd.DataFrame({"label": ["a"], "session_1": ["s"]})
    sources = SourceTables(
        {TableKind.WORDS: SourceTable(words, derived=frozenset({"session_1"}))},
        aggregate_char_boxes=True,
    )
    recipe = source_recipe(
        sources, {"words": {"trial": "session_1", "text": "label"}, "fixations": None}
    )
    assert recipe["derived"] == ["session_1"]
    source = cs.upload_source("Lab", recipe, words=True, fixations=False)
    # The loader merges the character boxes itself, so only the derived
    # column is left to recreate.
    assert "character boxes" not in source.note
    assert source.options["merge_character_boxes"] is True
    assert "`session_1`" in source.note and "file names" in source.note
    # The paths are placeholders, and the caveat says so — without implying
    # they are all there is to change.
    assert "`words.csv`" in source.note and "fixations.csv" not in source.note

    # A MultiplEYE dataset reads its session set again with its own loader.
    folder = cs.upload_source(
        "MPE",
        {"multipleye": {"root": "/d/MPE", "fixation_source": "fixations"}},
        words=True,
        fixations=True,
    )
    assert folder.kind == cs.SOURCE_MULTIPLEYE and folder.note == ""
    assert folder.options["root"] == "/d/MPE"
    uploaded = cs.upload_source(
        "MPE", {"multipleye": {"root": None}}, words=True, fixations=True
    )
    assert uploaded.kind == cs.SOURCE_MULTIPLEYE
    assert cs.MULTIPLEYE_ROOT_PLACEHOLDER in uploaded.note


def test_an_edited_mapping_is_restated_in_the_files_names():
    """✏️ Edit dataset stores a mapping onto the canonical columns; the
    snippet needs the columns of the files it reads."""
    import pandas as pd

    from scanpath_studio.dataio import data
    from scanpath_studio.dataio.column_names import source_schema
    from scanpath_studio.dataio.data_fields import TableKind

    columns = ["who", "episode", "wid", "L", "R", "T", "B", "extra"]
    names = data.normalize(
        TableKind.WORDS,
        pd.DataFrame({column: [1] for column in columns}),
        {
            "participant": "who",
            "trial": ["who", "episode"],
            "word_id": "wid",
            "left": "L",
            "right": "R",
            "top": "T",
            "bottom": "B",
        },
    ).names
    edited = {
        "participant": "participant_id",
        "trial": "trial_id",
        "text_id": "text_id",  # generated: the loader makes it again
        "word_id": "extra",  # carried through under its own name
        "x": "x",
        "y": "y",
        "width": "width",
        "height": "height",
    }
    restated, unresolved = source_schema(edited, names)
    assert unresolved == ()
    assert restated["participant"] == "who"
    assert restated["trial"] == ["who", "episode"]
    assert restated["text_id"] is None
    assert restated["word_id"] == "extra"
    assert (restated["left"], restated["right"]) == ("L", "R")
    assert (restated["top"], restated["bottom"]) == ("T", "B")
    assert restated["width"] is None and restated["x"] is None


def test_a_files_source_carries_its_column_mapping_in_both_forms():
    """`render --words … --word-schema …` read the files under that mapping, so
    its recipe has to pass the same mapping on — or the loader auto-detects."""
    source = cs.SnippetSource(
        kind=cs.SOURCE_FILES,
        options={
            "words": ["w.csv"],
            "fixations": ["f.csv"],
            "word_schema": {"trial": "TRIAL", "word_id": "IA_ID"},
            "fixation_schema": {"trial": "TRIAL", "duration": "DUR"},
        },
    )
    code = cs.reproduction_code(source, _state())
    assert "word_schema={" in code.python
    assert "'word_id': 'IA_ID'," in code.python
    assert "'duration': 'DUR'," in code.python
    flat = _one_line(code.cli)
    assert '--word-schema \'{"trial":"TRIAL","word_id":"IA_ID"}\'' in flat
    assert '--fixation-schema \'{"trial":"TRIAL","duration":"DUR"}\'' in flat
    ast.parse(code.python)


def test_figure_code_names_c_and_d_as_it_names_b():
    """C from another dataset and D from A's, in both forms."""
    out = _one_line(
        api.figure_code(
            kind="comparison",
            participant="p1",
            trial="t1",
            compare=("p2", "t2"),
            compare_extras=[
                {
                    "trial": ("p3", "t3"),
                    "screen": "s2",
                    "label": "Third",
                    "style": {"fixation_color": "#112233"},
                    "fixation_index_range": (2, 3),
                    "canvas": (1680, 1050),
                    "source_options": {
                        "words": "c_words.csv",
                        "fixations": ["c_1.csv", "c_2.csv"],
                        "word_schema": {"participant": "Reader"},
                        "derive": r"(?P<participant>.+)_words",
                    },
                },
                ("p4", "t4"),
            ],
            flavor="both",
        )
    )
    for part in (
        "words_c, fixations_c = sps.load_scanpath_data( 'c_words.csv',",
        "sps.CompareScanpath(('p3', 't3'), words=words_c, fixations=fixations_c, "
        "dataset='Dataset C', setup=setup_c, screen='s2', label='Third', "
        "style={'fixation_color': '#112233'}, fixation_index_range=(2, 3)), ('p4', 't4')]",
        "--compare-extra p3:t3 --compare-extra p4:t4",
        "--compare-words-c c_words.csv",
        """--compare-word-schema-c '{"participant":"Reader"}'""",
        "'--compare-derive-c=(?P<participant>.+)_words'",
        "--compare-canvas-c 1680x1050",
        "--fixation-index-range-c 2:3",
    ):
        assert part in out, part
    assert "C_WORDS" not in out


def test_an_extra_keeps_its_palettes_colours_beside_its_own():
    """A style names what it changes; the rest is the palette's for that letter,
    which the figure draws, so the recipe does not write other colours."""
    code = api.figure_code(
        kind="comparison",
        compare=("p2", "t2"),
        compare_extras=[
            {"trial": ("p3", "t3"), "style": {"fixation_color": "#112233"}}
        ],
        palette="print",
    )
    assert (
        "sps.CompareScanpath(('p3', 't3'), style={'fixation_color': '#112233'})" in code
    )


def test_figure_code_gives_a_replays_c_its_flags_apart():
    code = api.figure_code(
        kind="animation",
        compare=("p2", "t2"),
        compare_extras=[
            {"trial": ("p3", "t3"), "fixation_flags": {"short": {"mode": "hide"}}}
        ],
    )
    assert "sps.CompareScanpath(('p3', 't3'), fixation_flags=" in code


def test_figure_code_loads_c_and_b_from_a_named_dataset():
    code = api.figure_code(
        kind="comparison",
        compare=("p2", "t2"),
        compare_dataset="PoTeC",
        compare_source_options={"source": "potec", "root": "data/mine"},
        compare_extras=[{"trial": ("p3", "t3"), "source_options": {"source": "demo"}}],
        show_raw_gaze=True,
        flavor="both",
    )
    python, command = code.split("\n\nscanpath-studio render", 1)
    assert "words_b, fixations_b = sps.load_potec(\n    'data/mine'," in python
    assert "words_c, fixations_c = sps.load_sample_data()" in python
    assert "raw_gaze_c = sps.load_sample_raw_gaze()" in python
    assert "B_WORDS" not in python
    # Each is on the screen its dataset was recorded on.
    assert "canvas_width=1680,\n    canvas_height=1050," in python
    assert "canvas_width=2560,\n    canvas_height=1440," in python
    assert "--compare-words B_WORDS" in _one_line(command)
    assert "--compare-raw-gaze-c C_RAW_GAZE" in _one_line(command)


def test_figure_code_draws_a_c_that_has_only_samples():
    """As `render` draws it, and without the samples A has beside its fixations."""
    c = {"trial": ("p3", "t3"), "source_options": {"raw_gaze": "c_gaze.csv"}}
    options = {"kind": "comparison", "compare": ("p2", "t2"), "compare_extras": [c]}
    code = api.figure_code(**options, flavor="both")
    assert "raw_gaze=raw_gaze_c" in code
    assert "show_raw_gaze=False" not in code and "--no-show-raw-gaze" not in code
    assert "load_sample_raw_gaze" not in code and "--sample-raw-gaze" not in code
    assert "show_raw_gaze=False" in api.figure_code(**options, show_raw_gaze=False)
    b = api.figure_code(
        **options, compare_source_options={"source": "demo"}, flavor="both"
    )
    assert "raw_gaze=raw_gaze_c" in b
    assert "raw_gaze_b" not in b and "--compare-raw-gaze " not in b


def test_figure_code_does_not_give_a_the_samples_only_c_has():
    code = api.figure_code(
        kind="comparison",
        source="potec",
        compare=("p2", "t2"),
        compare_extras=[
            {"trial": ("p3", "t3"), "source_options": {"raw_gaze": "c_gaze.csv"}}
        ],
        show_raw_gaze=True,
    )
    assert "raw_gaze_c = sps.load_raw_gaze('c_gaze.csv')" in code
    assert "\nraw_gaze = " not in code


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"compare_extras": [("p", "t")]}, "needs kind=.comparison"),
        ({"compare_extras": [("p", "t")] * 3}, "at most 2; got 3"),
        (
            {"compare_source_options": {"source": "nowhere"}},
            r"compare_source_options\['source'\] must be one of demo",
        ),
        (
            {"compare_source_options": {"source": "potec", "words": "w.csv"}},
            "with source='potec' takes root",
        ),
        ({"compare_extras": ["p:t"]}, r"compare_extras\[0\]\['trial'\]"),
        ({"compare_extras": [{"screen": "s"}]}, r"compare_extras\[0\]\['trial'\]"),
        (
            {"compare_extras": [("p", "t"), {"trial": ("p", "t"), "trail": 1}]},
            r"compare_extras\[1\] takes .*got 'trail'",
        ),
        (
            {"compare_extras": [{"trial": ("p", "t"), "canvas": (800, 600)}]},
            "needs 'dataset' or 'source_options'",
        ),
        (
            {
                "compare_extras": [
                    {"trial": ("p", "t"), "source_options": {"wrods": "w.csv"}}
                ]
            },
            r"compare_extras\[0\]\['source_options'\] takes",
        ),
    ],
)
def test_figure_code_refuses_an_extra_it_cannot_write(options, message):
    with pytest.raises(ValueError, match=message):
        api.figure_code(**options)


def test_every_reading_is_scaled_to_the_screen_it_was_loaded_with(tmp_path, capsys):
    """Positions recorded as fractions of the screen: A and B get the size."""
    table = "participant_id,trial_id,x,y,duration,start\n{0},t,0.1,0.2,100,0\n"
    for reader in "ab":
        (tmp_path / f"{reader}.csv").write_text(table.format(reader))
    argv = ["render", "--fixations", str(tmp_path / "a.csv"), "-p", "a", "-t", "t"]
    argv += ["--compare-fixations", str(tmp_path / "b.csv")]
    argv += ["--compare-participant", "b", "--compare-trial", "t"]
    argv += ["--screen-size", "1920x1080", "-o", str(tmp_path / "o.html")]
    cli.main([*argv, "--print-code", "python"])
    assert capsys.readouterr().out.count("screen_size=(1920, 1080)") == 2


def test_render_args_hand_their_schemas_to_the_snippet_source():
    argv = ["--words", "w.csv", "--fixations", "f.csv"]
    argv += ["--word-schema", '{"trial": "TRIAL"}']
    args = cli._render_parser().parse_args(argv)
    source = cli._snippet_source_from_args(args)
    assert source.kind == cs.SOURCE_FILES
    assert source.options["word_schema"] == {"trial": "TRIAL"}
    assert "fixation_schema" not in source.options


@pytest.mark.parametrize(
    "shared,b", [(None, None), (["regression"], None), (["forward"], ["skip"])]
)
def test_cli_emits_as_own_empty_filter_and_bs_inherited_or_explicit_filter(
    shared, b, tmp_path, monkeypatch
):
    import shlex

    import plotly.graph_objects as go

    from scanpath_studio import cli
    from scanpath_studio.figures.figure_style import SACCADE_CLASS_ORDER

    options = {"style_a": {"saccade_types": iter([])}}
    if shared is not None:
        options["saccade_types"] = shared
    options["style_b"] = {"saccade_types": iter(b) if b is not None else None}
    command = api.figure_code(
        kind="comparison",
        participant="l37_273",
        trial="l37_273_2_1_1_Ele",
        compare=("l37_273", "l37_273_2_2_2_Adv"),
        source="demo",
        flavor="cli",
        output=str(tmp_path / "compare.html"),
        **options,
    )
    seen = {}

    def draw(*args, **kwargs):
        seen.update(kwargs)
        return go.Figure()

    monkeypatch.setattr(api, "compare_scanpaths", draw)
    cli.main(shlex.split(command.replace("\\\n", " "))[1:])
    assert seen["saccade_types"] == []
    assert set(seen["style_b"]["saccade_types"]) == set(
        b or shared or SACCADE_CLASS_ORDER
    )


def test_null_side_filters_keep_the_shared_fixation_and_saccade_filters():
    command = api.figure_code(
        kind="comparison",
        compare=("p", "t"),
        flavor="cli",
        saccade_types=["regression"],
        fixation_flags={"short": {"mode": "Hide", "threshold_ms": 500}},
        style_a={"saccade_types": None, "fixation_flags": None},
        style_b={"saccade_types": None, "fixation_flags": None},
    )
    assert "--saccade-types regression" in command
    assert "short=hide,threshold_ms=500" in command
    assert "--compare-saccade-types" not in command
    assert "--compare-fixation-flag" not in command
    assert "--fixation-flags-b" not in command


@pytest.fixture
def two_eye_fixations(tmp_path):
    path = tmp_path / "binocular.csv"
    path.write_text(
        "participant_id,trial_id,x,y,duration_ms,timestamp_ms,EYE_USED\n"
        "A,1,10,100,110,1000,LEFT\nA,1,14,100,110,1000,RIGHT\n"
        "A,1,200,100,120,1250,LEFT\nA,1,206,100,120,1250,RIGHT\n"
    )
    return path


def test_the_eye_filter_is_reproduced_by_the_code_and_the_command(
    two_eye_fixations, tmp_path
):
    source = cs.SnippetSource(
        kind=cs.SOURCE_FILES, options={"fixations": [two_eye_fixations]}
    )
    state = _state(participant="A", trial="1", eye="R")
    python = cs.python_snippet(source, state)
    assert "fixations = sps.choose_eye(fixations, 'R')" in python
    data = _reproduced_traces(source, state, tmp_path / "right.html")
    xs = [x for t in data if isinstance(t.get("x"), list) for x in t["x"]]
    assert {14, 206} <= set(xs)
    assert not {10, 200} & set(xs)
    scope: dict = {}
    exec(python, scope)  # noqa: S102 — the snippet under test
    drawn = [x for t in scope["fig"].data if t.x is not None for x in t.x]
    assert {14, 206} <= set(drawn)
    assert not {10, 200} & set(drawn)


def test_the_eye_filter_on_samples_alone_filters_the_samples(tmp_path):
    """A samples-only source has no fixations to narrow; its code keeps the
    chosen eye's samples and runs."""
    path = tmp_path / "binocular_gaze.csv"
    rows = [
        f"A,1,{t},{x + (0 if eye == 'L' else 500)},100,{eye}"
        for t, x in ((0, 10), (4, 12), (8, 14))
        for eye in ("L", "R")
    ]
    path.write_text(
        "participant_id,trial_id,timestamp_ms,x,y,eye\n" + "\n".join(rows) + "\n"
    )
    source = cs.SnippetSource(kind=cs.SOURCE_RAW_GAZE, options={"raw_gaze": [path]})
    state = cs.ViewRequest(
        mode=Mode.STATIC,
        settings={**api.figure_options("static"), "show_raw_gaze": True},
        participant="A",
        trial="1",
        eye="R",
    )
    python = cs.python_snippet(source, state)
    assert "fixations = sps.choose_eye" not in python
    assert "raw_gaze = sps.choose_eye(raw_gaze, 'R')" in python
    scope: dict = {}
    exec(python, scope)  # noqa: S102 — the snippet under test
    drawn = [x for t in scope["fig"].data if t.x is not None for x in t.x]
    assert drawn
    assert min(drawn) >= 500
