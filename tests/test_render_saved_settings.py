"""Draw the same reading from an app settings file, a script and the CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scanpath_studio import api, cli
from scanpath_studio.saved_view import read_view


@pytest.fixture(scope="module")
def sample():
    return api.load_sample_data(names="canonical")


def _file(mode="static", **options):
    return {
        "schema": 11,
        "mode": mode,
        "canvas_px": {"width": 2560, "height": 1440},
        "selection": {
            "participant_id": "l37_273",
            "trial_id": "l37_273_2_2_2_Adv",
            "screen_id": "Paragraph",
            "fixation_window": [25, 28],
        },
        "settings": {"show_saccades": True, "fixation_color": "#226644", **options},
    }


@pytest.mark.parametrize("mode", ["static", "replay", "comparison", "co_replay"])
def test_reproduce_both_windows_and_modes(sample, tmp_path, mode):
    config = _file(mode, illustration_reasons=[])
    selection = config["selection"]
    compares = mode in {"comparison", "co_replay"}
    if compares:
        selection["compare"] = {**selection, "fixation_window": [26, 28]}
        config["compare"] = [{}, {"saccade_classes": ["forward"]}]
    file = tmp_path / "figure.json"
    file.write_text(json.dumps(config))
    actual = api.figure_from_settings(*sample, file)
    reading = (selection["participant_id"], selection["trial_id"])
    kwargs = dict(
        canvas_size=(2560, 1440),
        screen="Paragraph",
        fix_index_range=(25, 28),
        **config["settings"],
    )
    kwargs.pop("illustration_reasons")
    if compares:
        kwargs.update(screen_b="Paragraph", fix_index_range_b=(26, 28))
    if mode in {"replay", "co_replay"}:
        expected = api.animate_scanpath(
            *sample, *reading, trial_b=reading if compares else None, **kwargs
        )
    elif compares:
        expected = api.compare_scanpaths(
            *sample,
            reading,
            reading,
            style_b={"saccade_classes": ["forward"]},
            **kwargs,
        )
    else:
        expected = api.plot_scanpath(*sample, *reading, **kwargs)
    assert actual.to_json() == expected.to_json()


@pytest.mark.parametrize("second_dataset", [False, True])
def test_saved_replay_draws_raw_gaze_from_its_source(
    sample, tmp_path, monkeypatch, second_dataset
):
    from scanpath_studio.replay_frames import READINGS

    config = _file(
        "co_replay" if second_dataset else "replay",
        show_raw_gaze=True,
        gaze_history="trail",
        gaze_trail_ms=90,
        gaze_fade=True,
    )
    config["data_source"] = "Bundled demo"
    selection = config["selection"]
    raw = api.load_sample_raw_gaze(names="canonical")
    args = []
    api_args = {"raw_gaze": raw}
    if second_dataset:
        samples_b = (
            raw[["x", "y", "timestamp_ms"]]
            .iloc[:3]
            .assign(participant_id="B", trial_id="T")
        )
        selection["compare"] = {
            "source": "Second dataset",
            "participant_id": "B",
            "trial_id": "T",
            "canvas_px": config["canvas_px"],
        }
        path = tmp_path / "b.csv"
        samples_b.to_csv(path, index=False)
        args.extend(["--compare-raw-gaze", str(path)])
        api_args["raw_gaze_b"] = samples_b
    settings = tmp_path / "replay.json"
    settings.write_text(json.dumps(config))
    figures = []
    monkeypatch.setattr(api, "save_figure", lambda fig, *a, **kw: figures.append(fig))
    cli.render(
        ["--settings", str(settings), *args, "-o", str(tmp_path / "replay.html")]
    )
    expected = api.figure_from_settings(*sample, settings, **api_args)
    for fig in (figures[0], expected):
        samples = [run for run in fig.layout.meta[READINGS] if "sample_slot" in run]
        assert len(samples) == 1 + int(second_dataset)
        assert all(
            run["history"] == "trail" and run["interval"] == 90 and run["fade"]
            for run in samples
        )
    assert [
        r["timestamps"] for r in figures[0].layout.meta[READINGS] if "sample_slot" in r
    ] == [r["timestamps"] for r in expected.layout.meta[READINGS] if "sample_slot" in r]


def test_palette_override_and_illustration(sample):
    config = _file(illustration_reasons=[], saccade_color="#ff0000")
    fig = api.figure_from_settings(*sample, config, palette="print")
    assert "fixation subset" in fig.layout.meta["illustration_reasons"]
    assert any(
        getattr(trace.line, "color", None) == "#7a7a7a"
        for trace in fig.data
        if hasattr(trace, "line")
    )


def test_cli_draws_a_saved_file_and_accepts_an_override(tmp_path, capsys):
    file = tmp_path / "figure.json"
    file.write_text(json.dumps(_file()))
    output = tmp_path / "figure.html"
    cli.render(
        [
            "--sample",
            "--settings",
            str(file),
            "--title",
            "Reader’s trial",
            "-o",
            str(output),
        ]
    )
    assert "Reader’s trial" in output.read_text()
    assert "l37_273_2_2_2_Adv" in capsys.readouterr().err


def test_canonical_switches_override_a_saved_view_in_both_directions(
    tmp_path, monkeypatch
):
    settings = _file(show_fixations=False, show_saccades=True)
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(settings))
    figures = []
    monkeypatch.setattr(
        api, "save_figure", lambda fig, *args, **kwargs: figures.append(fig)
    )
    cli.render(
        [
            "--sample",
            "--settings",
            str(path),
            "--show-fixations",
            "--no-show-saccades",
            "-o",
            str(tmp_path / "reading.html"),
        ]
    )
    expected = api.figure_from_settings(
        *api.load_sample_data(), settings, show_fixations=True, show_saccades=False
    )
    assert figures[0].to_json() == expected.to_json()


@pytest.mark.parametrize(
    "name,value",
    [
        ("marker_size_range", ["wrong", 4]),
        ("saccade_classes", [None]),
        ("show_fixations", "false"),
    ],
)
def test_malformed_option_names_the_field(name, value):
    with pytest.raises(ValueError, match=name):
        read_view(_file(**{name: value}))


def test_file_cannot_supply_an_image_path_or_second_data_table(tmp_path):
    view = read_view(
        _file(
            background_image=str(tmp_path / "local.png"), fixations_b="/tmp/local.csv"
        )
    )
    assert "background_image" not in view.settings
    assert "fixations_b" not in view.settings


def test_cross_dataset_needs_its_own_tables(sample):
    config = _file("comparison")
    config["selection"]["compare"] = {**config["selection"], "source": "Other lab"}
    with pytest.raises(ValueError, match="Other lab"):
        api.figure_from_settings(*sample, config)


@pytest.mark.parametrize(
    "file", sorted(Path("tests/fixtures/golden").glob("*/settings/*.json"))
)
def test_released_file_draws_its_paragraph(sample, file):
    view = read_view(file)
    assert view.screen == "Paragraph"
    fig = api.figure_from_settings(*sample, file)
    assert fig.layout.width or fig.layout.xaxis.range


def test_active_view_overrides_the_requested_comparison(tmp_path):
    config = _file("co_replay")
    config["rendered_view"] = {"mode": "replay"}
    config["data_source"] = "Bundled demo"
    file = tmp_path / "comparison.json"
    file.write_text(json.dumps(config))
    # B's dataset could be on another machine. A-only playback needs no B.
    out = tmp_path / "replay.html"
    cli.render(
        [
            "--settings",
            str(file),
            "--compare-fixations",
            "unavailable.csv",
            "-o",
            str(out),
        ]
    )
    assert "function frameAtTime(" in out.read_text()


def test_a_legacy_comparison_shares_the_marker_between_readers():
    config = _file(
        "co_replay",
        fixation_flags={
            "short": {"mode": "Off", "symbol": "diamond-open", "color": "#66cc33"}
        },
    )
    config["selection"]["compare"] = config["selection"].copy()
    config["compare"] = [
        {},
        {
            "saccade_classes": ["forward"],
            "fixation_flags": {"short": {"mode": "Highlight", "threshold_ms": 120}},
        },
    ]
    options = read_view(config).settings
    assert "saccade_classes" not in options["style_b"]
    assert options["fixation_flags_b"]["short"] == {
        "mode": "Highlight",
        "threshold_ms": 120,
        "symbol": "diamond-open",
        "color": "#66cc33",
    }


def test_title_pattern_and_the_readings_own_shifted_image(sample):
    config = _file(
        show_title=True,
        title_pattern="Reading {participant_id}",
        show_stimulus_image=True,
        stimulus_image_offset_x=20,
        stimulus_image_scale=1.5,
    )
    drawn = api.figure_from_settings(*sample, config)
    baseline = api.plot_scanpath(
        *sample,
        "l37_273",
        "l37_273_2_2_2_Adv",
        screen="Paragraph",
        show_stimulus_image=True,
    )
    image = drawn.layout.images[0]
    assert image.x == baseline.layout.images[0].x + 20
    assert image.sizex == baseline.layout.images[0].sizex * 1.5
    assert "Reading l37_273" in drawn.to_json()


def test_applies_saved_preprocessing_and_discloses_the_counts(sample, monkeypatch):
    monkeypatch.setenv("SCANPATH_EXPERIMENTAL", "1")
    config = _file()
    config["selection"].pop("fixation_window")
    config["preprocessing"] = {
        "enabled": True,
        "short_policy": "Discard",
        "short_threshold_ms": 300,
    }
    drawn = api.figure_from_settings(*sample, config)
    assert drawn.layout.meta["preprocessing"]["n_excluded"] > 0
    assert any("excluded" in (a.text or "") for a in drawn.layout.annotations)


def test_explicit_cli_disclosure_overrides_the_saved_reason(tmp_path, monkeypatch):
    file = tmp_path / "figure.json"
    file.write_text(json.dumps(_file(illustration_reasons=["fixation subset"])))
    captured = []

    def record(figure, path, **kwargs):
        captured.append(figure)
        return path

    monkeypatch.setattr(api, "save_figure", record)
    cli.render(
        [
            "--sample",
            "--settings",
            str(file),
            "--illustration-label",
            "hide",
            "-o",
            str(tmp_path / "reading.html"),
        ]
    )
    assert not (captured[0].layout.meta or {}).get("illustration_reasons")


def test_palette_overrides_apply_to_replays(sample):
    config = _file("replay", saccade_color="#ff0000")
    figure = api.figure_from_settings(*sample, config, palette="print")
    assert any(
        getattr(trace.line, "color", None) == "#7a7a7a"
        for trace in figure.data
        if hasattr(trace, "line")
    )


@pytest.mark.parametrize(
    "overrides", [{"palette": "print"}, {"style_b": {"opacity": 0.2}}]
)
def test_changing_appearance_preserves_both_readings_filters(overrides):
    config = _file("comparison")
    config["selection"]["compare"] = config["selection"].copy()
    filters = {
        "saccade_classes": ["regression"],
        "fixation_flags": {"short": {"mode": "Hide", "threshold_ms": 70}},
    }
    config["compare"] = [{}, filters]
    view = read_view(config)
    options = view.figure_options(overrides, view.mode)
    assert {key: options["style_b"][key] for key in filters} == filters


@pytest.mark.parametrize(
    ("measure", "word_fields", "expected_fields"),
    [
        (
            "first_fixation_ms",
            None,
            ["text", "word_id", "line_idx", "first_fixation_ms"],
        ),
        (None, None, ["text", "word_id", "line_idx"]),
        ("first_fixation_ms", [], []),
    ],
)
def test_bundle_tooltips_reopen_in_python_and_the_app(
    sample, tmp_path, measure, word_fields, expected_fields
):
    from zipfile import ZipFile

    from scanpath_studio.export import ExportOptions, OneTrial
    from tests.test_plot_config_restore import _restore_app, _run

    reader, trial = "l37_273", "l37_273_2_2_2_Adv"
    file = api.export_bundle(
        *sample,
        tmp_path / "trial.zip",
        options=ExportOptions(
            scope=OneTrial(reader, trial),
            screens=("Paragraph",),
            include_png=False,
            include_svg=False,
            include_html=True,
        ),
        word_hover_measure=measure,
        word_hover_fields=word_fields,
        fixation_hover_fields=[],
    )
    with ZipFile(file) as archive:
        config = json.loads(
            archive.read(
                next(
                    path
                    for path in archive.namelist()
                    if path.endswith("plot_config.json")
                )
            )
        )
    expected = api.plot_scanpath(
        *sample,
        reader,
        trial,
        screen="Paragraph",
        word_hover_measure=measure,
        word_hover_fields=word_fields,
        fixation_hover_fields=[],
    )
    restored = api.figure_from_settings(*sample, config)

    def word_trace(fig):
        return next(
            trace
            for trace in fig.data
            if trace.mode == "text" and trace.name == "words"
        )

    wanted, got = word_trace(expected), word_trace(restored)
    assert got.hovertemplate == wanted.hovertemplate
    from plotly.utils import PlotlyJSONEncoder

    assert json.dumps(got.customdata, cls=PlotlyJSONEncoder) == json.dumps(
        wanted.customdata, cls=PlotlyJSONEncoder
    )
    assert config["settings"]["word_hover_fields"] == word_fields
    at = _run(
        _restore_app,
        _config=config,
        global_word_hover_fields=["previous"],
        global_word_hover_measure="previous",
    )
    assert at.session_state["global_word_hover_measure"] == measure
    assert at.session_state["global_word_hover_fields"] == expected_fields
    assert at.session_state["global_fixation_hover_fields"] == []


def test_bundle_converts_numpy_values_to_json_scalars(sample, tmp_path):
    from zipfile import ZipFile

    import numpy as np

    from scanpath_studio.export import ExportOptions, OneTrial

    file = api.export_bundle(
        *sample,
        tmp_path / "numbers.zip",
        options=ExportOptions(
            scope=OneTrial("l37_273", "l37_273_2_2_2_Adv"),
            screens=("Paragraph",),
            include_png=False,
            include_svg=False,
        ),
        marker_size_range=(np.int64(11), np.int64(24)),
        marker_duration_range=(np.int32(90), np.int32(320)),
        line_spacing=np.float32(1.25),
        hollow_fixations=np.bool_(True),
        saccade_classes=iter(["forward"]),
    )
    with ZipFile(file) as archive:
        config = json.loads(
            archive.read(
                next(p for p in archive.namelist() if p.endswith("plot_config.json"))
            )
        )
    assert config["settings"]["saccade_classes"] == ["forward"]
    assert {
        key: config["settings"][key]
        for key in (
            "marker_size_range",
            "marker_duration_range",
            "line_spacing",
            "hollow_fixations",
        )
    } == {
        "marker_size_range": [11, 24],
        "marker_duration_range": [90, 320],
        "line_spacing": 1.25,
        "hollow_fixations": True,
    }
