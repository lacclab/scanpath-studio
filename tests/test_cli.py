"""Tests for the command-line interface (scanpath_studio.cli)."""

import pytest

from scanpath_studio import __version__, cli


@pytest.mark.parametrize("arg", ["-V", "--version", "version"])
def test_version_entry_never_imports_the_render_stack(arg, capsys):
    import subprocess
    import sys

    cli.main([arg])
    expected = capsys.readouterr().out
    probe = """
import runpy, sys
runpy.run_module("scanpath_studio", run_name="__main__")
assert not {"streamlit", "plotly", "pandas", "numpy"}.intersection(sys.modules)
"""
    assert (
        subprocess.check_output([sys.executable, "-c", probe, arg], text=True)
        == expected
    )


def test_version(capsys):
    cli.main(["--version"])
    assert capsys.readouterr().out.strip() == __version__


def test_help(capsys):
    cli.main(["--help"])
    out = capsys.readouterr().out
    assert "render" in out
    assert "streamlit run" in out


def test_default_launches_app(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "launch_app", lambda args: calls.append(args))
    cli.main([])
    cli.main(["run", "--server.port", "8502"])
    # Backward compat: bare streamlit flags forward to the app launcher.
    cli.main(["--server.port", "8502"])
    assert calls == [[], ["--server.port", "8502"], ["--server.port", "8502"]]


def test_render_requires_input_choice():
    with pytest.raises(SystemExit):
        cli.main(["render", "-o", "out.html"])  # neither --sample nor files
    with pytest.raises(SystemExit):
        cli.main(["render", "--sample", "--words", "w.csv", "-o", "out.html"])


def test_render_requires_output():
    with pytest.raises(SystemExit):
        cli.main(["render", "--sample"])


def test_render_list_trials(capsys):
    cli.main(["render", "--sample", "--list-trials"])
    out = capsys.readouterr().out
    assert "participant_id" in out
    assert "trial_id" in out


def test_render_sample_html(tmp_path, capsys):
    out_file = tmp_path / "scanpath.html"
    cli.main(["render", "--sample", "-o", str(out_file)])
    assert out_file.is_file()
    err = capsys.readouterr().err
    assert "Rendering participant=" in err


def test_render_thumbnail_flags(tmp_path):
    """The thumbnail-control flags parse and flow into the figure build."""
    import scanpath_studio as sps

    pid, tid = sps.list_trials(*sps.load_sample_data(names="canonical")).iloc[0]
    out_file = tmp_path / "thumb.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            pid,
            "-t",
            tid,
            "--marker-size-range",
            "4",
            "12",
            "--heatmap-colorscale",
            "Greens",
            "--fixation-colorscale",
            "Blues",
            "--width",
            "900",
            "--height",
            "600",
            "-o",
            str(out_file),
        ]
    )
    assert out_file.is_file()


def test_render_explicit_trial_with_flags(tmp_path):
    import scanpath_studio as sps

    pid, tid = sps.list_trials(*sps.load_sample_data(names="canonical")).iloc[0]
    out_file = tmp_path / "scanpath.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            pid,
            "-t",
            tid,
            "--no-heatmap",
            "--saccade-arrows",
            "--canvas",
            "2560x1440",
            "-o",
            str(out_file),
        ]
    )
    assert out_file.is_file()


def test_render_forwards_saccade_styling(tmp_path, monkeypatch):
    # The --saccade-* flags must reach the figure builder via plot_scanpath.
    from scanpath_studio import api

    captured = {}

    def fake_plot(words, fixations, participant=None, trial=None, **kwargs):
        captured.update(kwargs)
        return "FIG"

    monkeypatch.setattr(api, "plot_scanpath", fake_plot)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: path)
    cli.main(
        [
            "render",
            "--sample",
            "--saccade-color",
            "#ff0000",
            "--saccade-style",
            "dash",
            "--saccade-width",
            "6",
            "-o",
            str(tmp_path / "x.html"),
        ]
    )
    assert captured["saccade_color"] == "#ff0000"
    assert captured["saccade_style"] == "dash"
    assert captured["saccade_width"] == 6.0


def test_render_forwards_saccade_color_by_type(tmp_path, monkeypatch):
    # --saccade-color-by-type flips the mode; --saccade-type-color overrides a
    # class colour and implies the mode.
    from scanpath_studio import api

    captured = {}

    def fake_plot(words, fixations, participant=None, trial=None, **kwargs):
        captured.update(kwargs)
        return "FIG"

    monkeypatch.setattr(api, "plot_scanpath", fake_plot)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: path)
    cli.main(
        [
            "render",
            "--sample",
            "--saccade-type-color",
            "regression=#000000",
            "-o",
            str(tmp_path / "x.html"),
        ]
    )
    assert captured["saccade_color_mode"] == "By type"
    assert captured["saccade_type_colors"]["regression"] == "#000000"
    # Untouched classes keep their default palette colour.
    assert captured["saccade_type_colors"]["forward"] != "#000000"


def test_render_forwards_heatmap_norm(tmp_path, monkeypatch):
    # --heatmap-norm log reaches the figure builder as "Log".
    from scanpath_studio import api

    captured = {}

    def fake_plot(words, fixations, participant=None, trial=None, **kwargs):
        captured.update(kwargs)
        return "FIG"

    monkeypatch.setattr(api, "plot_scanpath", fake_plot)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: path)
    cli.main(
        ["render", "--sample", "--heatmap-norm", "log", "-o", str(tmp_path / "x.html")]
    )
    assert captured["heatmap_norm"] == "Log"


def test_render_forwards_linear_reading_flags(tmp_path, monkeypatch):
    # --saccade-arcs / --snap-fixations (+ --snap-position) reach the figure
    # builder.
    from scanpath_studio import api

    captured = {}

    def fake_plot(words, fixations, participant=None, trial=None, **kwargs):
        captured.update(kwargs)
        return "FIG"

    monkeypatch.setattr(api, "plot_scanpath", fake_plot)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: path)
    cli.main(
        [
            "render",
            "--sample",
            "--saccade-arcs",
            "--snap-fixations",
            "--snap-position",
            "0.25",
            "-o",
            str(tmp_path / "x.html"),
        ]
    )
    assert captured["saccade_render_mode"] == "Arc"
    assert captured["fixation_snap_to_line"] is True
    assert captured["fixation_snap_position"] == 0.25


def test_render_saccade_type_color_rejects_bad_class(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(
            [
                "render",
                "--sample",
                "--saccade-type-color",
                "nonsense=#000000",
                "-o",
                str(tmp_path / "x.html"),
            ]
        )


def test_render_animate_forwards_saccade_styling(tmp_path, monkeypatch):
    # The animation builder honors the saccade trio too, so --animate forwards it.
    from scanpath_studio import api

    captured = {}

    def fake_anim(words, fixations, participant=None, trial=None, **kwargs):
        captured.update(kwargs)
        return "FIG"

    monkeypatch.setattr(api, "animate_scanpath", fake_anim)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: path)
    cli.main(
        [
            "render",
            "--sample",
            "--animate",
            "--saccade-color",
            "#00ff00",
            "--saccade-width",
            "5",
            "-o",
            str(tmp_path / "a.html"),
        ]
    )
    assert captured["saccade_color"] == "#00ff00"
    assert captured["saccade_width"] == 5.0


def test_render_animate_html(tmp_path):
    out_file = tmp_path / "anim.html"
    cli.main(["render", "--sample", "--animate", "-o", str(out_file)])
    assert out_file.is_file()


def test_render_animate_autoplays_by_default(tmp_path):
    # The saved interactive HTML auto-starts the replay — on the wall-clock
    # player, which reads the autoplay flag.
    out_file = tmp_path / "anim.html"
    cli.main(["render", "--sample", "--animate", "-o", str(out_file)])
    html = out_file.read_text(encoding="utf-8")
    assert "plotly_buttonclicked" in html
    assert '"scanpath_autoplay":true' in html


def test_render_animate_no_autoplay_flag(tmp_path):
    # --no-autoplay saves a figure that opens paused.
    out_file = tmp_path / "anim.html"
    cli.main(["render", "--sample", "--animate", "--no-autoplay", "-o", str(out_file)])
    html = out_file.read_text(encoding="utf-8")
    assert '"scanpath_autoplay":false' in html
    assert "Plotly.animate('" not in html


def test_render_animate_rejects_non_html(tmp_path):
    with pytest.raises(SystemExit, match="html"):
        cli.main(["render", "--sample", "--animate", "-o", str(tmp_path / "a.png")])


def test_render_unknown_trial_exits():
    with pytest.raises(SystemExit):
        cli.main(
            ["render", "--sample", "-p", "nobody", "-t", "nothing", "-o", "x.html"]
        )


def test_render_unknown_trial_without_participant_exits(tmp_path):
    # A mistyped -t without -p must error, not silently render
    # the dataset's first trial.
    out_file = tmp_path / "x.html"
    with pytest.raises(SystemExit, match="No trial matches"):
        cli.main(["render", "--sample", "-t", "no_such_trial", "-o", str(out_file)])
    assert not out_file.exists()


def test_render_trial_only_resolves_matching_participant(tmp_path, capsys):
    # A valid -t without -p picks a participant that actually has that trial.
    import scanpath_studio as sps

    combos = sps.list_trials(*sps.load_sample_data(names="canonical"))
    _pid, tid = combos.iloc[-1]
    out_file = tmp_path / "x.html"
    cli.main(["render", "--sample", "-t", tid, "-o", str(out_file)])
    assert out_file.is_file()
    assert f"trial={tid}" in capsys.readouterr().err


def test_render_bad_canvas_exits():
    with pytest.raises(SystemExit, match="--canvas"):
        cli.main(["render", "--sample", "--canvas", "huge", "-o", "x.html"])
    with pytest.raises(SystemExit, match="positive"):
        cli.main(["render", "--sample", "--canvas", "0x1440", "-o", "x.html"])


def test_render_animate_warns_on_unsupported_flags(tmp_path, capsys):
    # `color_by` is supported — `animate_scanpath` colours the replay by it.
    # The heatmap and the arc schematic are what the replay genuinely cannot
    # draw.
    out_file = tmp_path / "anim.html"
    cli.main(
        [
            "render",
            "--sample",
            "--animate",
            "--heatmap",
            "--saccade-arcs",
            # A real column of the demo's fixations (they carry no
            # `pass_index`).
            "--color-by",
            "duration_ms",
            "-o",
            str(out_file),
        ]
    )
    assert out_file.is_file()
    err = capsys.readouterr().err
    assert "ignoring" in err
    assert "--heatmap" in err and "--saccade-arcs" in err
    assert "color" not in err.split("ignoring them:")[1]


def test_render_animate_forwards_every_option_the_replay_takes(tmp_path, monkeypatch):
    """The forwarded set is `figure_options("animation")`, not a hand-kept list.

    A hand-kept list drifts — silently dropping options the builder honours,
    such as the marker shape, the flat colour and the palette — so an
    animation snippet copied from the app would replay a different figure."""
    from scanpath_studio import api

    captured = {}

    def fake_anim(words, fixations, participant=None, trial=None, **kwargs):
        captured.update(kwargs)
        return "FIG"

    monkeypatch.setattr(api, "animate_scanpath", fake_anim)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: path)
    cli.main(
        [
            "render",
            "--sample",
            "--animate",
            "--fixation-symbol",
            "diamond",
            "--fixation-color",
            "#ff0000",
            "--palette",
            "High contrast",
            "--color-by",
            "duration_ms",
            "--marker-size-range",
            "4",
            "12",
            "--fixation-colorscale",
            "Blues",
            "-o",
            str(tmp_path / "a.html"),
        ]
    )
    assert captured["fixation_symbol"] == "diamond"
    assert captured["fixation_color"] == "#ff0000"
    assert captured["palette"] == "High contrast"
    assert captured["color_by"] == "duration_ms"
    assert captured["marker_size_range"] == (4, 12)
    assert captured["fixation_colorscale"] == "Blues"
    # Nothing outside the replay's own option set is handed to it.
    assert set(captured) - {"palette"} <= set(api.figure_options("animation")) | {
        "playback_speed",
        "autoplay",
        "fixation_index_range",
        "illustration_label",
        "canvas_size",
        "base_font_size",
        "font_family",
        "title",
        "caption",
        "screen",
        "column_names",  # the dataset's names, for the replay's text
    }


_PNG_1x1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d49444154789c6360000002000100052301e20000000049454e44ae"
    "426082"
)


def test_render_stimulus_image_embeds_and_dims(tmp_path):
    # --stimulus-image overlays an image; --stimulus-image-opacity dims it.
    img = tmp_path / "stim.png"
    img.write_bytes(_PNG_1x1)
    out_file = tmp_path / "out.html"
    cli.main(
        [
            "render",
            "--sample",
            "--stimulus-image",
            str(img),
            "--stimulus-image-opacity",
            "0.3",
            "-o",
            str(out_file),
        ]
    )
    html = out_file.read_text(encoding="utf-8")
    assert "data:image/png;base64" in html  # the image is embedded
    assert '"opacity":0.3' in html or '"opacity": 0.3' in html


def test_render_stimulus_image_origin_and_size(tmp_path):
    # Explicit size + origin place a crop in fixation coordinates.
    img = tmp_path / "stim.png"
    img.write_bytes(_PNG_1x1)
    out_file = tmp_path / "out.html"
    cli.main(
        [
            "render",
            "--sample",
            "--stimulus-image",
            str(img),
            "--stimulus-image-size",
            "1310x991",
            "--stimulus-image-origin",
            "305,44",
            "-o",
            str(out_file),
        ]
    )
    assert out_file.is_file()


@pytest.mark.parametrize("value", ["nan,0", "0,inf", "1e400,0", "1,2,3"])
def test_a_stimulus_image_origin_is_two_finite_numbers(value):
    with pytest.raises(SystemExit, match="X,Y"):
        cli._parse_xy(value)


def test_render_stimulus_image_bad_origin_exits(tmp_path):
    img = tmp_path / "stim.png"
    img.write_bytes(_PNG_1x1)
    with pytest.raises(SystemExit, match="X,Y"):
        cli.main(
            [
                "render",
                "--sample",
                "--stimulus-image",
                str(img),
                "--stimulus-image-origin",
                "nope",
                "-o",
                str(tmp_path / "x.html"),
            ]
        )


def test_render_animate_forwards_stimulus_image(tmp_path):
    # The animation honours the stimulus image too.
    img = tmp_path / "stim.png"
    img.write_bytes(_PNG_1x1)
    out_file = tmp_path / "anim.html"
    cli.main(
        [
            "render",
            "--sample",
            "--animate",
            "--stimulus-image",
            str(img),
            "-o",
            str(out_file),
        ]
    )
    assert "data:image/png;base64" in out_file.read_text(encoding="utf-8")


def test_render_separable_layers(tmp_path, monkeypatch):
    # --separable-layers writes a <output>_layers/ folder. Stub the writers
    # to avoid Kaleido/Chrome; assert the CLI targets the right dir + format.
    from pathlib import Path

    from scanpath_studio import api

    captured = {}
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: Path(path))

    def fake_layers(fig, directory, **k):
        captured["dir"] = str(directory)
        captured["fmt"] = k.get("fmt")
        return {"word_boxes": Path(directory) / "word_boxes.svg"}

    monkeypatch.setattr(api, "save_figure_layers", fake_layers)
    cli.main(
        ["render", "--sample", "--separable-layers", "-o", str(tmp_path / "fig.svg")]
    )
    assert captured["dir"].endswith("fig_layers")
    assert captured["fmt"] == "svg"


def test_render_separable_layers_skips_html(tmp_path, monkeypatch, capsys):
    # A non-image output (or --animate) can't be split into vector layers.
    from pathlib import Path

    from scanpath_studio import api

    called = []
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: Path(path))
    monkeypatch.setattr(
        api, "save_figure_layers", lambda *a, **k: called.append(1) or {}
    )
    cli.main(
        ["render", "--sample", "--separable-layers", "-o", str(tmp_path / "fig.html")]
    )
    assert called == []  # skipped
    assert "separable-layers" in capsys.readouterr().err


def test_render_from_files(tmp_path):
    from scanpath_studio.dataio import data as data_module

    words_raw, fix_raw = data_module.load_sample_data()
    words_path = tmp_path / "ia.csv"
    fix_path = tmp_path / "fix.csv"
    words_raw.to_csv(words_path, index=False)
    fix_raw.to_csv(fix_path, index=False)

    out_file = tmp_path / "out.html"
    cli.main(
        [
            "render",
            "--words",
            str(words_path),
            "--fixations",
            str(fix_path),
            "-o",
            str(out_file),
        ]
    )
    assert out_file.is_file()


def test_render_multipart_manifest_lists_and_renders_all_screens(tmp_path, capsys):
    import json

    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data

    words, fixations = make_multipart_synthetic_data()
    words["page_code"] = words.pop("screen_id")
    fixations["page_code"] = fixations.pop("screen_id")
    words = words.drop(columns=["screen_index", "canvas_width", "canvas_height"])
    fixations = fixations.drop(
        columns=["screen_index", "canvas_width", "canvas_height"]
    )
    words_path, fixations_path = tmp_path / "words.csv", tmp_path / "fixations.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fixations_path, index=False)
    manifest = {
        "trials": [
            {
                "participant_id": "synthetic",
                "trial_id": "multipart_demo",
                "parts": [
                    {
                        "screen_id": screen,
                        "screen_index": index,
                        "canvas_width": width,
                        "canvas_height": height,
                        "words": {"page_code": screen},
                        "fixations": {"page_code": screen},
                    }
                    for index, (screen, (width, height)) in enumerate(
                        (("intro", (640, 480)), ("question", (800, 600))), start=1
                    )
                ],
            }
        ]
    }
    manifest_path = tmp_path / "parts.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    common = [
        "render",
        "--words",
        str(words_path),
        "--fixations",
        str(fixations_path),
        "--trial-screens-manifest",
        str(manifest_path),
    ]
    cli.main([*common, "--list-screens"])
    assert "intro" in capsys.readouterr().out

    output = tmp_path / "parent.html"
    cli.main([*common, "--all-screens", "-o", str(output)])
    assert (tmp_path / "parent__screen-001-intro.html").is_file()
    assert (tmp_path / "parent__screen-002-question.html").is_file()

    cli.main(
        [
            *common,
            "--all-screens",
            "--dpi",
            "600",
            "-o",
            str(tmp_path / "Fig.2.PUBLICATION.JSON"),
        ]
    )
    for screen in ("001-intro", "002-question"):
        name = f"Fig.2__screen-{screen}"
        doc = json.loads((tmp_path / f"{name}.PUBLICATION.JSON").read_bytes())
        assert doc["name"] == name
        assert doc["dpi"] == 600
        assert doc["schema"] == "scanpath-studio/publication/1"

    # --screens: only the screens named, each keeping its place in the trial.
    chosen = tmp_path / "chosen.html"
    cli.main([*common, "--screens", "question", "-o", str(chosen)])
    assert (tmp_path / "chosen__screen-002-question.html").is_file()
    assert not (tmp_path / "chosen__screen-001-intro.html").exists()
    with pytest.raises(SystemExit, match="no screen 'nope'"):
        cli.main([*common, "--screens", "nope", "-o", str(chosen)])
    with pytest.raises(SystemExit, match="--screen renders one screen"):
        cli.main(
            [*common, "--screens", "intro", "--screen", "intro", "-o", str(chosen)]
        )


def test_render_fixations_only_multifile(tmp_path):
    """Fixations-only, multi-file glob input renders without a words table."""
    from scanpath_studio.dataio import data as data_module

    _, fix_raw = data_module.load_sample_data()
    for pid, group in fix_raw.groupby("participant_id"):
        group.to_csv(tmp_path / f"{pid}.csv", index=False)

    out_file = tmp_path / "out.html"
    cli.main(["render", "--fixations", str(tmp_path / "*.csv"), "-o", str(out_file)])
    assert out_file.is_file()


def test_render_potec_conflicts_with_other_inputs():
    with pytest.raises(SystemExit, match="exactly one input"):
        cli.main(["render", "--potec", "d", "--sample", "-o", "out.html"])


def test_render_potec_narrows_by_the_text_in_a_reader_text_trial(tmp_path, monkeypatch):
    """A PoTeC trial is ``<reader>_<text>``; ``-t 0_b0`` loads text b0
    and renders that reader's reading of it."""
    from scanpath_studio.dataio import potec

    calls = []
    real = potec.load_potec

    def fake_load_potec(root, **kwargs):
        calls.append(kwargs)
        return real(root, **{**kwargs, "download": False})

    root = tmp_path / "potec"
    _write_tiny_potec(root)
    monkeypatch.setattr(potec, "load_potec", fake_load_potec)
    out_file = tmp_path / "out.html"
    cli.main(
        ["render", "--potec", str(root), "-p", "0", "-t", "0_b0", "-o", str(out_file)]
    )
    assert calls[0]["texts"] == ["b0"]
    assert out_file.is_file()


def _write_tiny_potec(root) -> None:
    """One text (b0) read by reader 0, in PoTeC's on-disk layout."""
    import pandas as pd

    (root / "stimuli" / "aoi_texts").mkdir(parents=True)
    (root / "stimuli" / "word_aoi_texts").mkdir(parents=True)
    (root / "eyetracking_data" / "scanpaths").mkdir(parents=True)
    (root / "eyetracking_data" / "fixations_uncorrected").mkdir(parents=True)
    pd.DataFrame(
        {
            "aoi_type": ["0 RECTANGLE"] * 3,
            "aoi": [1, 2, 3],
            "start_x": [80, 93, 115],
            "start_y": [21] * 3,
            "end_x": [93, 115, 137],
            "end_y": [99] * 3,
            "character": list("Um "),
            "line": [1] * 3,
        }
    ).to_csv(root / "stimuli" / "aoi_texts" / "b0.ias", sep="\t", index=False)
    pd.DataFrame(
        {
            "aoi_type": ["0 RECTANGLE"],
            "aoi": [1.0],
            "start_x": [80.0],
            "start_y": [21.0],
            "end_x": [137.0],
            "end_y": [99.0],
            "word": ["Um"],
        }
    ).to_csv(
        root / "stimuli" / "word_aoi_texts" / "word_aoi_b0.tsv", sep="\t", index=False
    )
    pd.DataFrame(
        {
            "fixation_index": [1, 2],
            "fixation_position_x": [85.0, 105.0],
            "fixation_position_y": [58.0, 61.0],
        }
    ).to_csv(
        root
        / "eyetracking_data"
        / "fixations_uncorrected"
        / "reader0_b0_uncorrected_fixations.tsv",
        sep="\t",
        index=False,
    )
    pd.DataFrame(
        {
            "fixation_index": [1, 2],
            "original_fixation_index": [1, 2],
            "fixation_duration": [210, 190],
            "line": [1, 1],
            "aoi": [1, 2],
            "reader_id": [0, 0],
            "text_id": ["b0", "b0"],
            "word_index_in_text": [1, 1],
            "word": ["Um", "Um"],
        }
    ).to_csv(
        root / "eyetracking_data" / "scanpaths" / "reader0_b0_scanpath.tsv",
        sep="\t",
        index=False,
    )


def test_render_authoring_json(tmp_path):
    from scanpath_studio.figures.authoring import (
        authoring_json,
        default_events,
        layout_text,
    )

    words = layout_text("alpha beta")
    source = tmp_path / "authored.json"
    source.write_text(
        authoring_json("alpha beta", default_events(words)), encoding="utf-8"
    )
    output = tmp_path / "authored.html"
    cli.main(["render", "--authoring", str(source), "-o", str(output)])
    assert output.is_file()


def test_analyze_and_corpus_commands(tmp_path):
    import pandas as pd

    from scanpath_studio.dataio import data as data_module
    from tests.conftest import demo_text_slice

    words, fixations = demo_text_slice(*data_module.load_sample_data())
    words_path = tmp_path / "ia.csv"
    fixations_path = tmp_path / "fixations.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fixations_path, index=False)
    output_dir = tmp_path / "analysis"
    cli.main(
        [
            "analyze",
            "--words",
            str(words_path),
            "--fixations",
            str(fixations_path),
            "--output-dir",
            str(output_dir),
        ]
    )
    assert (output_dir / "saccades.csv").is_file()
    assert (output_dir / "sentence_measures.csv").is_file()
    assert (output_dir / "run_config.json").is_file()

    tidy = tmp_path / "tidy.csv"
    pd.DataFrame({"value": [100.0, 120.0, 140.0]}).to_csv(tidy, index=False)
    figure = tmp_path / "corpus.html"
    cli.main(
        [
            "corpus",
            "--input",
            str(tidy),
            "--kind",
            "distribution",
            "--output",
            str(figure),
        ]
    )
    assert figure.is_file()


# `scanpath-studio cache` is the terminal view of the on-device
# recovery cache the app writes on localhost/desktop.


def _seed_cache(state_dir):
    """Write a cache the way a local app session would."""
    import pandas as pd

    from scanpath_studio.dataio import persistence

    session = {
        "_datasets": {
            "Corpus": {
                "words": pd.DataFrame({"trial_id": ["t1"], "text": ["hello"]}),
                "fixations": pd.DataFrame({"trial_id": ["t1"], "duration_ms": [120]}),
                "raw_gaze": pd.DataFrame(),
            }
        },
        "global_show_heatmap": True,
    }
    persistence.save_state(session, state_dir)


def test_cache_reports_nothing_stored(tmp_path, monkeypatch, capsys):
    # Both env vars pinned: the reported folder AND whether a local run would
    # save must not depend on the developer's shell.
    monkeypatch.delenv("SCANPATH_STUDIO_PERSIST", raising=False)
    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
    cli.main(["cache"])
    out = capsys.readouterr().out
    assert str(tmp_path) in out
    assert "Saving:  enabled" in out
    assert "Stored:  nothing" in out


def test_cache_reports_what_is_stored_and_clears_it(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("SCANPATH_STUDIO_PERSIST", raising=False)
    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
    _seed_cache(tmp_path)

    cli.main(["cache"])
    out = capsys.readouterr().out
    assert "1 dataset: Corpus" in out
    assert "2 rows" in out
    assert "(s)" not in out  # real plurals

    cli.main(["cache", "--clear"])
    assert "Cleared" in capsys.readouterr().out
    assert not (tmp_path / "manifest.json").exists()

    cli.main(["cache", "--clear"])
    assert "Nothing stored" in capsys.readouterr().out


def test_cache_help_names_the_folder_variable(capsys):
    with pytest.raises(SystemExit):
        cli.main(["cache", "--help"])
    assert "SCANPATH_STUDIO_STATE_DIR" in capsys.readouterr().out


def test_counts_are_plural_words():
    assert cli._count(0, "dataset") == "no datasets"
    assert cli._count(1, "annotated trial") == "1 annotated trial"
    assert cli._count(205, "setting") == "205 settings"


def test_cache_names_a_damaged_dataset(tmp_path, monkeypatch, capsys):
    """A stored dataset whose file is gone is listed as damaged — the app holds
    it back and keeps it — beside the ones that restore."""
    import json as json_module

    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
    _seed_cache(tmp_path)
    # A fresh name per write — the manifest says which file is Words.
    manifest = json_module.loads((tmp_path / "manifest.json").read_text("utf-8"))
    (tmp_path / manifest["datasets"]["Corpus"]["frames"]["words"]).unlink()

    cli.main(["cache"])
    out = capsys.readouterr().out
    assert "Damaged: Corpus — a stored file is missing" in out

    cli.main(["cache", "--json"])
    status = json_module.loads(capsys.readouterr().out)
    assert status["datasets"] == []
    assert [entry["name"] for entry in status["damaged"]] == ["Corpus"]


def test_cache_path_and_json_output(tmp_path, monkeypatch, capsys):
    import json as json_module

    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
    _seed_cache(tmp_path)

    cli.main(["cache", "--path"])
    assert capsys.readouterr().out.strip() == str(tmp_path)

    cli.main(["cache", "--json"])
    status = json_module.loads(capsys.readouterr().out)
    assert status["readable"] and status["rows"] == 2
    assert status["directory"] == str(tmp_path)


def test_cache_reports_the_env_override(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "0")
    cli.main(["cache"])
    out = capsys.readouterr().out
    assert "Saving:  disabled (SCANPATH_STUDIO_PERSIST=off)" in out


def test_no_persist_flag_is_consumed_before_streamlit(monkeypatch):
    """`--no-persist` is ours: it sets the env var and never reaches streamlit.

    Streamlit would reject the unknown flag, so the launcher has to strip it —
    assert on the `sys.argv` handed to `streamlit run`, not just the env var.
    """
    import os

    # setenv (not delenv) so monkeypatch records the variable and restores it at
    # teardown — launch_app writes the real os.environ, and an unrecorded write
    # would leak "persistence off" into every test that runs after this one.
    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setattr("streamlit.web.cli.main", lambda: 0)
    monkeypatch.setattr(cli.sys, "argv", [])

    with pytest.raises(SystemExit):
        cli.launch_app(["--no-persist", "--server.port", "8502"])

    assert os.environ["SCANPATH_STUDIO_PERSIST"] == "0"
    assert "--no-persist" not in cli.sys.argv
    assert cli.sys.argv[-2:] == ["--server.port", "8502"]


def test_python_dash_m_reaches_the_cli(tmp_path):
    """``python -m scanpath_studio`` is a documented entry point (README, docs).

    Run it as a real subprocess rather than importing ``__main__``: the thing
    that can break is the ``if __name__ == "__main__"`` wiring itself, and an
    import never executes that branch. ``--version`` is the cheapest command
    that proves the dispatch reached ``cli.main``.
    """
    import subprocess
    import sys

    from scanpath_studio import __version__

    result = subprocess.run(
        [sys.executable, "-m", "scanpath_studio", "--version"],
        capture_output=True,
        text=True,
        timeout=120,
        cwd=tmp_path,  # outside the repo, so it runs the installed package
    )
    assert result.returncode == 0, result.stderr
    assert __version__ in (result.stdout + result.stderr)


# --- compare mode on the CLI ------------------------------------------------
# These pin the headless spelling of compare mode. `_SAMPLE_TRIAL_*` are two real trials of the bundled demo — a
# renamed sample would break these loudly rather than silently comparing a
# trial against itself.
_SAMPLE_PARTICIPANT = "l37_273"
_SAMPLE_TRIAL_A = "l37_273_2_1_1_Ele"
_SAMPLE_TRIAL_B = "l37_273_2_1_3_Adv"


def test_render_compare_with_writes_a_figure(tmp_path):
    out = tmp_path / "cmp.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "-o",
            str(out),
        ]
    )
    assert out.exists() and out.stat().st_size > 0


@pytest.mark.parametrize("layout", ["overlay", "side-by-side", "stacked"])
def test_render_compare_layouts(tmp_path, layout):
    out = tmp_path / f"cmp_{layout}.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "--compare-layout",
            layout,
            "-o",
            str(out),
        ]
    )
    assert out.exists()


def test_render_compare_forwards_layout_and_stimulus(tmp_path, monkeypatch):
    """The flags must reach `api.compare_scanpaths`, not just parse."""
    from scanpath_studio import api

    seen = {}
    real = api.compare_scanpaths

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "compare_scanpaths", spy)
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "--compare-layout",
            "stacked",
            "--compare-stimulus",
            "b",
            "-o",
            str(tmp_path / "cmp.html"),
        ]
    )
    assert seen["layout"] == "stacked"
    assert seen["compare_stimulus"] == "b"


def test_render_compare_across_two_datasets(tmp_path):
    """B from a second pair of tables — the cross-dataset half of compare."""
    from scanpath_studio import api

    words, fixations = api.load_sample_data(names="canonical")
    words_path = tmp_path / "words_b.csv"
    fix_path = tmp_path / "fix_b.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fix_path, index=False)

    out = tmp_path / "cross.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "--compare-words",
            str(words_path),
            "--compare-fixations",
            str(fix_path),
            "--compare-canvas",
            "2560x1440",
            "--canvas",
            "2560x1440",
            "--compare-dataset-name",
            "Second corpus",
            "-o",
            str(out),
        ]
    )
    assert out.exists() and out.stat().st_size > 0


def _second_corpus(tmp_path) -> tuple[str, str]:
    """The sample tables written as another dataset's files."""
    from scanpath_studio import api

    words, fixations = api.load_sample_data(names="canonical")
    words_path, fix_path = tmp_path / "words_c.csv", tmp_path / "fix_c.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fix_path, index=False)
    return str(words_path), str(fix_path)


def _compare_with_c(*flags: str) -> list[str]:
    return [
        "render",
        "--sample",
        "-p",
        _SAMPLE_PARTICIPANT,
        "-t",
        _SAMPLE_TRIAL_A,
        "--compare-participant",
        _SAMPLE_PARTICIPANT,
        "--compare-trial",
        _SAMPLE_TRIAL_B,
        "--compare-extra",
        f"{_SAMPLE_PARTICIPANT}:{_SAMPLE_TRIAL_A}",
        *flags,
    ]


def test_render_draws_c_from_its_own_dataset(tmp_path, monkeypatch, capsys):
    """``--compare-words-c`` makes C a reading of that dataset: looked up in
    its tables and named by its dataset, like a second dataset's B, and the
    printed recipe loads it the same way."""
    from scanpath_studio import api

    words_c, fix_c = _second_corpus(tmp_path)
    drawn = []
    monkeypatch.setattr(api, "save_figure", lambda fig, *_a, **_k: drawn.append(fig))
    cli.main(
        _compare_with_c(
            "--compare-words-c",
            words_c,
            "--compare-fixations-c",
            fix_c,
            "--compare-dataset-name-c",
            "Pilot",
            "--compare-canvas-c",
            "2560x1440",
            "--print-code",
            "both",
            "-o",
            str(tmp_path / "c.html"),
        )
    )
    names = {trace.name for trace in drawn[0].data if trace.name}
    assert any(f"Pilot · {_SAMPLE_PARTICIPANT}" in name for name in names)
    printed = capsys.readouterr().out
    assert "words_c, fixations_c = sps.load_scanpath_data(" in printed
    assert "words=words_c, fixations=fixations_c, dataset='Pilot'" in printed
    assert "setup=setup_c" in printed
    assert f"--compare-words-c {words_c}" in printed.replace("\\\n  ", "")


def test_render_refuses_c_s_dataset_flags_it_cannot_use(tmp_path):
    words_c, _ = _second_corpus(tmp_path)
    with pytest.raises(SystemExit, match="need its tables"):
        cli.main(_compare_with_c("--compare-dataset-name-c", "Pilot"))
    with pytest.raises(SystemExit, match="--compare-words-d sets scanpath D"):
        cli.main(_compare_with_c("--compare-words-d", words_c))
    with pytest.raises(SystemExit, match="maps a table"):
        cli.main(
            _compare_with_c(
                "--compare-words-c", words_c, "--compare-fixation-schema-c", "{}"
            )
        )


def test_render_names_c_s_screen_flag_when_its_screen_differs(tmp_path):
    words_c, fix_c = _second_corpus(tmp_path)
    with pytest.raises(SystemExit, match="state it with --compare-canvas-c"):
        cli.main(
            _compare_with_c(
                "--compare-words-c",
                words_c,
                "--compare-fixations-c",
                fix_c,
                "-o",
                str(tmp_path / "c.html"),
            )
        )


def test_render_compare_overlay_refuses_two_different_screens(tmp_path):
    """Headless refuses rather than silently handing back a split layout."""
    from scanpath_studio import api

    words, fixations = api.load_sample_data(names="canonical")
    words_path = tmp_path / "words_b.csv"
    fix_path = tmp_path / "fix_b.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fix_path, index=False)

    with pytest.raises(SystemExit) as excinfo:
        cli.main(
            [
                "render",
                "--sample",
                "-p",
                _SAMPLE_PARTICIPANT,
                "-t",
                _SAMPLE_TRIAL_A,
                "--compare-participant",
                _SAMPLE_PARTICIPANT,
                "--compare-trial",
                _SAMPLE_TRIAL_B,
                "--compare-words",
                str(words_path),
                "--compare-fixations",
                str(fix_path),
                "--canvas",
                "2560x1440",
                "--compare-canvas",
                "1680x1050",
                "--compare-layout",
                "overlay",
                "-o",
                str(tmp_path / "cross.html"),
            ]
        )
    message = str(excinfo.value)
    assert "1680" in message
    # A CLI user is told the CLI's flag, not the API's keyword — and
    # not that the app's side-by-side fallback happened, since nothing was drawn.
    assert "--compare-layout side-by-side" in message
    assert "layout='side_by_side'" not in message
    assert "side by side instead" not in message


@pytest.mark.parametrize("animate", [False, True])
@pytest.mark.parametrize("explicit", [False, True])
def test_meco_comparisons_warn_only_for_the_default_canvas(
    tmp_path, monkeypatch, caplog, capsys, animate, explicit
):
    """Even the same dimensions are known when supplied by the user."""
    from tests.test_meco import WAVE_1, _report, _save

    _save(tmp_path, monkeypatch, WAVE_1, _report("ru", "ru_1"))
    other = tmp_path / "other.csv"
    other.write_text(
        "participant_id,trial_id,x,y,duration_ms,timestamp_ms\np,t,100,120,200,0\n"
    )
    cli.main(
        [
            "render",
            "--meco",
            str(tmp_path),
            "--compare-fixations",
            str(other),
            "--compare-participant",
            "p",
            "--compare-trial",
            "t",
            "--compare-canvas",
            "1920x1080",
            *(["--canvas", "1920x1080"] if explicit else []),
            *(["--animate"] if animate else []),
            "--print-code",
            "both",
            "-o",
            str(tmp_path / "comparison.html"),
        ]
    )
    assert ("1920×1080" in caplog.text) is not explicit
    printed = capsys.readouterr().out
    assert ("sps.Provenance.ASSUMED" in printed) is not explicit
    assert ("--canvas 1920x1080" in printed) is explicit


@pytest.mark.parametrize("animate", [False, True])
def test_meco_comparisons_within_one_wave_also_warn(
    tmp_path, monkeypatch, caplog, animate
):
    import pandas as pd

    from tests.test_meco import WAVE_1, _report, _save

    report = pd.concat([_report("ru", "ru_1"), _report("en", "en_1")])
    _save(tmp_path, monkeypatch, WAVE_1, report)
    cli.main(
        [
            "render",
            "--meco",
            str(tmp_path),
            "-p",
            "en_1",
            "-t",
            "en_1-3",
            "--compare-participant",
            "ru_1",
            "--compare-trial",
            "ru_1-3",
            *(["--animate"] if animate else []),
            "-o",
            str(tmp_path / "same-wave.html"),
        ]
    )
    assert "1920×1080" in caplog.text


def test_compare_setup_snapshot_comes_from_a_stated_canvas_only():
    """A stated canvas is a known screen, and says nothing; no canvas leaves the
    screen to `api.compare_scanpaths`, which reads it off the data. Nothing
    else builds one: a snapshot around the *default* canvas (ASSUMED) would
    replace the data's own screen in the gate with one nobody stated."""
    from scanpath_studio.dataio.experimental_setup import Provenance, setups_comparable

    assert cli._compare_setup_snapshot(None) is None
    stated = cli._compare_setup_snapshot((1680, 1050))
    assert stated.canvas == (1680, 1050)
    assert stated.screen_provenance is Provenance.MEASURED
    assert setups_comparable(stated, stated) == (True, "")


@pytest.mark.parametrize(
    "flag",
    [
        "--monitor-mm",
        "--viewing-distance",
        "--compare-monitor-mm",
        "--compare-viewing-distance",
    ],
)
def test_render_takes_no_physical_display_geometry(flag, tmp_path, capsys):
    """`render` takes no physical display geometry: the overlay rule is about
    pixels (a gate, not a rescaling), so no figure would depend on it."""
    out = tmp_path / "unused.html"
    with pytest.raises(SystemExit):
        cli.main(["render", "--sample", flag, "520", "-o", str(out)])
    assert f"unrecognized arguments: {flag}" in capsys.readouterr().err
    assert not out.exists()


def _render_flag_help(flag: str) -> str:
    parser = cli._render_parser()
    (action,) = [action for action in parser._actions if flag in action.option_strings]
    return action.help


def test_compare_layout_help_states_the_equal_canvas_rule():
    """An overlay across two datasets needs equal canvases and nothing more —
    an unrecorded screen overlays with a warning — so the help does not ask
    for "the same known screen"."""
    help_text = _render_flag_help("--compare-layout")
    assert "known screen" not in help_text
    assert "canvas" in help_text and "warning" in help_text


def test_color_by_help_offers_line():
    """`--color-by line` is the line option, as in the app's select."""
    assert "line" in _render_flag_help("--color-by")


def test_an_explicit_flag_wins_over_the_illustration_preset(tmp_path, monkeypatch):
    """Every explicit flag wins over the `--illustration` preset, as an
    explicit option does in `plot_scanpath(illustration=True, …)`: a preset
    applied after `--color-by`, the layer switches and the saccade colouring
    would override them, so `--color-by line` would draw flat."""
    captured = _captured_static(
        tmp_path,
        monkeypatch,
        [
            "--illustration",
            "--color-by",
            "line",
            "--no-labels",
            "--saccade-color-by-type",
        ],
    )
    assert captured["color_by"] == "line"
    assert captured["show_text"] is False
    assert captured["saccade_color_mode"] == "By type"
    # What the command didn't state still comes from the preset.
    assert captured["show_word_boxes"] is False
    assert captured["saccade_render_mode"] == "Arc"


def test_the_illustration_preset_alone_is_unchanged(tmp_path, monkeypatch):
    from scanpath_studio.figures.figure_style import UNIFORM_COLOR_FIELD

    captured = _captured_static(tmp_path, monkeypatch, ["--illustration"])
    assert captured["color_by"] == UNIFORM_COLOR_FIELD
    assert captured["show_text"] is True
    assert captured["show_word_boxes"] is False
    assert captured["saccade_color_mode"] == "One color"


def test_render_color_by_line_colours_each_fixation_by_its_line(tmp_path):
    """`--color-by line` colours by line, not one flat colour."""
    out = tmp_path / "lines.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--color-by",
            "line",
            "-o",
            str(out),
        ]
    )
    assert "Line 1" in out.read_text(encoding="utf-8")


def test_render_compare_with_rejects_all_screens(tmp_path):
    """This combination is refused with a message, not an UnboundLocalError."""
    with pytest.raises(SystemExit) as excinfo:
        cli.main(
            [
                "render",
                "--sample",
                "--compare-participant",
                _SAMPLE_PARTICIPANT,
                "--compare-trial",
                _SAMPLE_TRIAL_B,
                "--all-screens",
                "-o",
                str(tmp_path / "cmp.html"),
            ]
        )
    assert "--all-screens" in str(excinfo.value)


def test_render_animate_with_compare_co_animates(tmp_path, monkeypatch):
    """`--animate --compare-participant …` co-animates rather than silently dropping
    the comparison.

    The app renders a dual co-animation when both modes are on, so the CLI
    must be able to produce one too.
    """
    from scanpath_studio import api

    seen = {}
    real = api.animate_scanpath

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "animate_scanpath", spy)
    out = tmp_path / "dual.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "--animate",
            "-o",
            str(out),
        ]
    )
    assert out.exists()
    assert seen["trial_b"] == (_SAMPLE_PARTICIPANT, _SAMPLE_TRIAL_B)


def test_render_animate_compare_rejects_two_screens(tmp_path):
    """A co-animation is an overlay on one clock, so it needs one screen."""
    from scanpath_studio import api

    words, fixations = api.load_sample_data(names="canonical")
    words_path = tmp_path / "words_b.csv"
    fix_path = tmp_path / "fix_b.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fix_path, index=False)

    with pytest.raises(SystemExit) as excinfo:
        cli.main(
            [
                "render",
                "--sample",
                "-p",
                _SAMPLE_PARTICIPANT,
                "-t",
                _SAMPLE_TRIAL_A,
                "--compare-participant",
                _SAMPLE_PARTICIPANT,
                "--compare-trial",
                _SAMPLE_TRIAL_B,
                "--compare-words",
                str(words_path),
                "--compare-fixations",
                str(fix_path),
                "--canvas",
                "2560x1440",
                "--compare-canvas",
                "1680x1050",
                "--animate",
                "-o",
                str(tmp_path / "dual.html"),
            ]
        )
    message = str(excinfo.value)
    assert "1680" in message
    assert "side by side instead" not in message
    # Dropping --animate alone lands on the default overlay, refused just the
    # same — so the way out names the layout flag too.
    assert "--compare-layout side-by-side" in message
    # Both screens were stated, so there is nothing to say about inferring one.
    assert "read off" not in message


def test_render_animate_compare_reads_an_unstated_screen_off_the_data(tmp_path):
    """Without --compare-canvas the co-animation reads B's screen off its data
    and refuses, as the static overlay does, rather than going ahead unchecked.
    B here is a demo trial, whose data spans more than the 1680x1050 stated
    for A."""
    from scanpath_studio import api

    words, fixations = api.load_sample_data(names="canonical")
    words_path = tmp_path / "words_b.csv"
    fix_path = tmp_path / "fix_b.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fix_path, index=False)

    with pytest.raises(SystemExit) as excinfo:
        cli.main(
            [
                "render",
                "--sample",
                "-p",
                _SAMPLE_PARTICIPANT,
                "-t",
                _SAMPLE_TRIAL_A,
                "--compare-participant",
                _SAMPLE_PARTICIPANT,
                "--compare-trial",
                _SAMPLE_TRIAL_B,
                "--compare-words",
                str(words_path),
                "--compare-fixations",
                str(fix_path),
                "--canvas",
                "1680x1050",
                "--animate",
                "-o",
                str(tmp_path / "dual.html"),
            ]
        )
    message = str(excinfo.value)
    assert "different screens (1680×1050 and " in message
    assert "--compare-layout side-by-side" in message
    # B's screen was only inferred, so the refusal names the flag that states it.
    assert "read off its data" in message and "--compare-canvas" in message


def test_render_animate_compare_leaves_one_datasets_pair_alone(tmp_path):
    """--compare-participant/--compare-trial alone draw B from A's dataset, so a stated --canvas
    that B's own extents would not infer must not refuse the pair."""
    out = tmp_path / "dual.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "--canvas",
            "1680x1050",
            "--animate",
            "-o",
            str(out),
        ]
    )
    assert out.exists()


# ---------------------------------------------------------------------------
# Settings the Python form carries must have a `render` flag (four-surface rule)
# ---------------------------------------------------------------------------
def _captured_static(tmp_path, monkeypatch, argv):
    """Run ``render`` with a stubbed builder and return its keyword arguments."""
    from scanpath_studio import api

    captured = {}

    def fake_plot(words, fixations, participant=None, trial=None, **kwargs):
        captured.update(kwargs)
        return "FIG"

    monkeypatch.setattr(api, "plot_scanpath", fake_plot)
    monkeypatch.setattr(api, "animate_scanpath", fake_plot)
    monkeypatch.setattr(api, "save_figure", lambda fig, path, **k: path)
    cli.main(["render", "--sample", *argv, "-o", str(tmp_path / "x.html")])
    return captured


def test_render_forwards_the_fixation_index_window(tmp_path, monkeypatch):
    """The fixation-index window has a `render` flag, so the CLI draws the
    same window the Python form does, not the whole trial."""
    captured = _captured_static(
        tmp_path, monkeypatch, ["--fixation-index-range", "3:9"]
    )
    assert captured["fixation_index_range"] == (3, 9)


def test_the_replay_takes_the_fixation_index_window_too(tmp_path, monkeypatch):
    captured = _captured_static(
        tmp_path, monkeypatch, ["--animate", "--fixation-index-range", "2:5"]
    )
    assert captured["fixation_index_range"] == (2, 5)


def test_a_comparison_takes_the_fixation_index_window_too(tmp_path, monkeypatch):
    """The compare branch passes `fixation_index_range` to `compare_scanpaths`, so
    `--compare-participant … --fixation-index-range 1:10` does not draw both whole trials."""
    from scanpath_studio import api

    captured = {}
    real = api.compare_scanpaths

    def spy(*args, **kwargs):
        captured.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "compare_scanpaths", spy)
    out = tmp_path / "cmp.html"
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "--fixation-index-range",
            "1:10",
            "-o",
            str(out),
        ]
    )
    assert captured["fixation_index_range"] == (1, 10)
    assert out.exists()


@pytest.mark.parametrize("bad", ["3", "0:9", "9:3", "a:b"])
def test_a_malformed_fixation_index_window_is_refused(tmp_path, monkeypatch, bad):
    with pytest.raises(SystemExit):
        _captured_static(tmp_path, monkeypatch, ["--fixation-index-range", bad])


def test_render_forwards_the_critical_span_pair(tmp_path, monkeypatch):
    captured = _captured_static(
        tmp_path,
        monkeypatch,
        ["--highlight-column", "is_critical", "--highlight-style", "mark-border"],
    )
    assert captured["highlight_column"] == "is_critical"
    assert captured["highlight_style"] == "Mark border"


def test_an_empty_highlight_column_means_highlight_nothing(tmp_path, monkeypatch):
    """Not the same as omitting the flag: the default is OneStop's answer span,
    so "mark nothing" has to be sayable."""
    captured = _captured_static(tmp_path, monkeypatch, ["--highlight-column", ""])
    assert captured["highlight_column"] is None


def test_render_forwards_fixation_flags_one_category_per_flag(tmp_path, monkeypatch):
    captured = _captured_static(
        tmp_path,
        monkeypatch,
        [
            "--fixation-flag",
            "short=hide,threshold_ms=80",
            "--fixation-flag",
            "oob=highlight,symbol=x,color=#ff0000",
        ],
    )
    flags = captured["fixation_flags"]
    assert flags["short"] == {"mode": "Hide", "threshold_ms": 80.0}
    assert flags["oob"] == {"mode": "Highlight", "symbol": "x", "color": "#ff0000"}
    # A category nobody named is absent, which the builder reads as Off.
    assert "long" not in flags


@pytest.mark.parametrize(
    "bad",
    [
        "nosuch=hide",
        "short=nosuch",
        "short",
        "oob=hide,threshold_ms=80",  # oob has no duration threshold
        "short=hide,color=red",  # not #RRGGBB
        "short=hide,symbol=wiggle",
    ],
)
def test_a_malformed_fixation_flag_is_refused(tmp_path, monkeypatch, bad):
    with pytest.raises(SystemExit):
        _captured_static(tmp_path, monkeypatch, ["--fixation-flag", bad])


# ---------------------------------------------------------------------------
# A user-triggerable mistake is a message, never a traceback
# ---------------------------------------------------------------------------
def _renamed_sample(tmp_path):
    """The raw demo with its id/box columns renamed past auto-detection."""
    from scanpath_studio.dataio import data as data_module

    words, fixations = data_module.load_sample_data()
    words = words.rename(
        columns={
            "unique_trial_id": "reading",
            "IA_ID": "tok",
            "IA_LEFT": "l",
            "IA_RIGHT": "r",
            "IA_TOP": "t",
            "IA_BOTTOM": "b",
        }
    ).drop(columns=["paragraph_id", "trial_index"], errors="ignore")
    fixations = fixations.rename(
        columns={"unique_trial_id": "reading", "CURRENT_FIX_DURATION": "dur"}
    ).drop(columns=["paragraph_id", "trial_index"], errors="ignore")
    words_path, fix_path = tmp_path / "ia.csv", tmp_path / "fix.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fix_path, index=False)
    return words_path, fix_path


def test_render_a_missing_table_is_a_message(tmp_path):
    missing = tmp_path / "nope.csv"
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["render", "--words", str(missing), "-o", str(tmp_path / "x.html")])
    assert str(missing) in str(excinfo.value)


def test_render_unrecognised_columns_point_at_the_schema_flag(tmp_path):
    """The API's hint names `word_schema={…}`, which a shell cannot pass."""
    words_path, fix_path = _renamed_sample(tmp_path)
    with pytest.raises(SystemExit) as excinfo:
        cli.main(
            [
                "render",
                "--words",
                str(words_path),
                "--fixations",
                str(fix_path),
                "-o",
                str(tmp_path / "x.html"),
            ]
        )
    message = str(excinfo.value)
    assert "--word-schema '{" in message
    assert "word_schema=" not in message
    assert "Word ID" in message


def test_render_maps_unrecognised_columns_with_the_schema_flags(tmp_path):
    """Inline JSON for one table, a .json file for the other."""
    import json

    words_path, fix_path = _renamed_sample(tmp_path)
    word_schema = {
        "participant": "participant_id",
        "trial": "reading",
        "word_id": "tok",
        "text": "IA_LABEL",
        "left": "l",
        "right": "r",
        "top": "t",
        "bottom": "b",
    }
    fixation_schema_path = tmp_path / "fixation_schema.json"
    fixation_schema_path.write_text(
        json.dumps(
            {
                "participant": "participant_id",
                "trial": "reading",
                "duration": "dur",
                "x": "CURRENT_FIX_X",
                "y": "CURRENT_FIX_Y",
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "mapped.html"
    cli.main(
        [
            "render",
            "--words",
            str(words_path),
            "--fixations",
            str(fix_path),
            "--word-schema",
            json.dumps(word_schema),
            "--fixation-schema",
            str(fixation_schema_path),
            "-o",
            str(out),
        ]
    )
    assert out.is_file()


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--sample", "--word-schema", "{}"], "--words"),
        (["--words", "w.csv", "--word-schema", "{not json"], "not valid JSON"),
        (["--words", "w.csv", "--word-schema", '["trial"]'], "JSON object"),
        (["--words", "w.csv", "--word-schema", "no/such.json"], "readable file"),
    ],
)
def test_a_malformed_schema_flag_is_refused(tmp_path, argv, expected):
    with pytest.raises(SystemExit, match=expected):
        cli.main(["render", *argv, "-o", str(tmp_path / "x.html")])


def test_a_mistyped_mapped_column_points_at_the_flag(tmp_path):
    words_path, _ = _renamed_sample(tmp_path)
    with pytest.raises(SystemExit) as excinfo:
        cli.main(
            [
                "render",
                "--words",
                str(words_path),
                "--word-schema",
                '{"trial": "readng", "word_id": "tok", "left": "l", "right": "r", '
                '"top": "t", "bottom": "b"}',
                "-o",
                str(tmp_path / "x.html"),
            ]
        )
    message = str(excinfo.value)
    assert "--word-schema['trial'] = 'readng'" in message
    assert "'reading'" in message  # the closest real column


def test_analyze_takes_the_schema_flags_and_reports_cleanly(tmp_path):
    words_path, fix_path = _renamed_sample(tmp_path)
    base = [
        "analyze",
        "--words",
        str(words_path),
        "--fixations",
        str(fix_path),
        "--output-dir",
        str(tmp_path / "out"),
    ]
    with pytest.raises(SystemExit, match="--word-schema"):
        cli.main(base)
    with pytest.raises(SystemExit, match="nope.csv"):
        cli.main([*base[:2], str(tmp_path / "nope.csv"), *base[3:]])


def test_corpus_reports_a_missing_input_and_a_missing_column(tmp_path):
    import pandas as pd

    with pytest.raises(SystemExit, match="--input"):
        cli.main(
            [
                "corpus",
                "--input",
                str(tmp_path / "nope.csv"),
                "--kind",
                "profile",
                "--output",
                str(tmp_path / "x.html"),
            ]
        )
    tidy = tmp_path / "tidy.csv"
    pd.DataFrame({"word_id": [1, 2], "val": [3.0, 4.0]}).to_csv(tidy, index=False)
    with pytest.raises(SystemExit, match="'value'.*--value-col"):
        cli.main(
            [
                "corpus",
                "--input",
                str(tidy),
                "--kind",
                "profile",
                "--output",
                str(tmp_path / "x.html"),
            ]
        )


@pytest.mark.parametrize("flag", ["--heatmap-colorscale", "--fixation-colorscale"])
def test_an_unknown_colorscale_is_refused_before_the_load(tmp_path, capsys, flag):
    out = tmp_path / "x.html"
    with pytest.raises(SystemExit):
        cli.main(["render", "--sample", flag, "Viridiss", "-o", str(out)])
    assert not out.exists()
    err = capsys.readouterr().err
    assert "unknown colorscale 'Viridiss'" in err and "viridis" in err


def test_a_reversed_or_lowercase_colorscale_is_accepted():
    parser = cli._render_parser()
    args = parser.parse_args(
        [
            "--sample",
            "--heatmap-colorscale",
            "greens",
            "--fixation-colorscale",
            "Viridis_r",
        ]
    )
    assert args.heatmap_colorscale == "greens"
    assert args.fixation_colorscale == "Viridis_r"


@pytest.mark.parametrize("layout", ["side-by-side", "stacked"])
def test_compare_stimulus_on_a_split_layout_is_named_as_ignored(
    tmp_path, capsys, layout
):
    """Each split panel draws its own stimulus, so the choice does nothing
    there, and the CLI says it is ignored."""
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "--compare-layout",
            layout,
            "--compare-stimulus",
            "b",
            "-o",
            str(tmp_path / "x.html"),
        ]
    )
    err = capsys.readouterr().err
    assert "--compare-stimulus b only applies to --compare-layout overlay" in err


def test_compare_stimulus_on_an_overlay_is_not_warned_about(tmp_path, capsys):
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            _SAMPLE_PARTICIPANT,
            "-t",
            _SAMPLE_TRIAL_A,
            "--compare-participant",
            _SAMPLE_PARTICIPANT,
            "--compare-trial",
            _SAMPLE_TRIAL_B,
            "--compare-stimulus",
            "b",
            "-o",
            str(tmp_path / "x.html"),
        ]
    )
    assert "--compare-stimulus" not in capsys.readouterr().err


# ---------------------------------------------------------------------------
# No empty artefacts from a successful exit
# ---------------------------------------------------------------------------
def test_analyze_writes_a_readable_cleaning_qa_with_preprocessing_off(tmp_path):
    """With the default `--short-policy off`, `cleaning_qa.csv` holds one "Off"
    row per trial, as the bundle's does — never a single newline, which
    `pd.read_csv` refuses."""
    import pandas as pd

    from scanpath_studio.dataio import data as data_module
    from tests.conftest import demo_text_slice

    words, fixations = demo_text_slice(*data_module.load_sample_data())
    words.to_csv(tmp_path / "ia.csv", index=False)
    fixations.to_csv(tmp_path / "fix.csv", index=False)
    out = tmp_path / "analysis"
    cli.main(
        [
            "analyze",
            "--words",
            str(tmp_path / "ia.csv"),
            "--fixations",
            str(tmp_path / "fix.csv"),
            "--output-dir",
            str(out),
        ]
    )
    qa = pd.read_csv(out / "cleaning_qa.csv")
    assert not qa.empty
    assert set(qa["short_policy"]) == {"Off"}
    assert (qa["n_excluded"] == 0).all()
    # Every table `analyze` writes has at least a header.
    for path in out.glob("*.csv"):
        assert path.stat().st_size > 1, path.name


def test_analyze_keeps_the_preprocessing_report_when_it_ran(tmp_path):
    import pandas as pd

    from scanpath_studio.dataio import data as data_module
    from tests.conftest import demo_text_slice

    words, fixations = demo_text_slice(*data_module.load_sample_data())
    words.to_csv(tmp_path / "ia.csv", index=False)
    fixations.to_csv(tmp_path / "fix.csv", index=False)
    out = tmp_path / "analysis"
    cli.main(
        [
            "analyze",
            "--words",
            str(tmp_path / "ia.csv"),
            "--fixations",
            str(tmp_path / "fix.csv"),
            "--output-dir",
            str(out),
            "--short-policy",
            "discard",
        ]
    )
    qa = pd.read_csv(out / "cleaning_qa.csv")
    assert set(qa["short_policy"]) == {"Discard"}


def test_corpus_difference_without_a_diff_column_is_refused(tmp_path):
    """The builder's "no data" placeholder is right for the app's empty states,
    but headlessly it would be an empty figure behind an exit code of 0."""
    import pandas as pd

    tidy = tmp_path / "tidy.csv"
    pd.DataFrame({"word_id": [1, 2], "value": [3.0, 4.0]}).to_csv(tidy, index=False)
    out = tmp_path / "x.html"
    with pytest.raises(SystemExit, match="'diff'"):
        cli.main(
            [
                "corpus",
                "--input",
                str(tidy),
                "--kind",
                "difference",
                "--output",
                str(out),
            ]
        )
    assert not out.exists()


@pytest.mark.parametrize(
    ("flag", "value"), [("--color-by", "nosuchfield"), ("--highlight-column", "nosuch")]
)
def test_render_refuses_a_column_the_data_does_not_have(tmp_path, flag, value):
    """Neither exits 0 with a flat-coloured / unmarked figure."""
    out = tmp_path / "x.html"
    with pytest.raises(SystemExit, match=f"{flag} on the CLI"):
        cli.main(["render", "--sample", flag, value, "-o", str(out)])
    assert not out.exists()


# ---------------------------------------------------------------------------
# The package root and the command line say what they mean
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("word", ["rendr", "analyse", "foo"])
def test_a_mistyped_command_is_refused_not_forwarded(monkeypatch, word):
    """A bare word must not reach `streamlit run` as a script argument — which
    would die on "No such option" when flags followed, and launch the app when
    none did."""
    calls = []
    monkeypatch.setattr(cli, "launch_app", lambda args: calls.append(args))
    with pytest.raises(SystemExit, match=f"unknown command {word!r}"):
        cli.main([word, "--sample"])
    assert calls == []


def test_a_near_miss_command_is_named(monkeypatch):
    monkeypatch.setattr(cli, "launch_app", lambda args: None)
    with pytest.raises(SystemExit, match="did you mean 'render'"):
        cli.main(["rendr", "--sample"])


def test_streamlit_flags_and_script_paths_still_launch_the_app(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "launch_app", lambda args: calls.append(args))
    cli.main(["--server.headless", "true"])
    cli.main(["streamlit_app.py"])
    assert calls == [["--server.headless", "true"], ["streamlit_app.py"]]


def test_the_sample_help_names_the_readers_it_ships(capsys):
    """The demo is four participants, every one with fixations."""
    with pytest.raises(SystemExit):
        cli.main(["render", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "3-participant" not in out and "3 readers" not in out
    assert "36 trials by 4 participants" in out


# ---------------------------------------------------------------------------
# A local launch listens on this computer only
# ---------------------------------------------------------------------------
def _launch_argv(monkeypatch, tmp_path, extra_args, *, config: str | None = None):
    """`launch_app`'s argv with Streamlit stubbed and its config files pinned
    to one temp file, so a developer's own ~/.streamlit cannot leak in."""
    from streamlit import config as st_config
    from streamlit.web import cli as st_cli

    config_path = tmp_path / "config.toml"
    if config is not None:
        config_path.write_text(config, encoding="utf-8")
    monkeypatch.setattr(st_config, "get_config_files", lambda name: [str(config_path)])
    monkeypatch.delenv("STREAMLIT_SERVER_ADDRESS", raising=False)
    seen: dict = {}

    def fake_main():
        seen["argv"] = list(cli.sys.argv)
        return 0

    monkeypatch.setattr(st_cli, "main", fake_main)
    monkeypatch.setattr(cli.sys, "exit", lambda *a, **k: None)
    monkeypatch.setattr(cli.sys, "argv", list(cli.sys.argv))
    cli.launch_app(extra_args)
    return seen["argv"]


def test_a_launch_binds_loopback_by_default(monkeypatch, tmp_path):
    """Streamlit's default is 0.0.0.0, and the app has no login."""
    argv = _launch_argv(monkeypatch, tmp_path, [])
    assert "--server.address=127.0.0.1" in argv


@pytest.mark.parametrize(
    "extra", [["--server.address", "0.0.0.0"], ["--server.address=0.0.0.0"]]
)
def test_an_address_flag_the_user_passes_wins(monkeypatch, tmp_path, extra):
    argv = _launch_argv(monkeypatch, tmp_path, extra)
    assert "--server.address=127.0.0.1" not in argv
    assert argv[-len(extra) :] == extra


def test_an_address_from_the_environment_or_config_wins(monkeypatch, tmp_path):
    argv = _launch_argv(
        monkeypatch, tmp_path, [], config='[server]\naddress = "0.0.0.0"\n'
    )
    assert not any(arg.startswith("--server.address") for arg in argv)

    from streamlit import config as st_config
    from streamlit.web import cli as st_cli

    monkeypatch.setattr(st_config, "get_config_files", lambda name: [])
    monkeypatch.setenv("STREAMLIT_SERVER_ADDRESS", "0.0.0.0")
    monkeypatch.setattr(st_cli, "main", lambda: 0)
    cli.launch_app([])
    assert not any(arg.startswith("--server.address") for arg in cli.sys.argv)


def test_the_address_flag_is_a_real_streamlit_option():
    from streamlit import config as st_config

    st_config.get_config_options()
    assert "server.address" in st_config._config_options_template


# ---------------------------------------------------------------------------
# No Deploy button in the header
# ---------------------------------------------------------------------------
def test_a_launch_hides_the_deploy_button(monkeypatch, tmp_path):
    argv = _launch_argv(monkeypatch, tmp_path, [])
    assert "--client.toolbarMode=viewer" in argv


def test_a_toolbar_flag_the_user_passes_wins(monkeypatch, tmp_path):
    argv = _launch_argv(monkeypatch, tmp_path, ["--client.toolbarMode=developer"])
    assert "--client.toolbarMode=viewer" not in argv


def test_the_toolbar_mode_is_set_on_every_launch_path():
    import tomllib
    from pathlib import Path

    from streamlit import config as st_config

    st_config.get_config_options()
    assert (
        "viewer" in st_config._config_options_template["client.toolbarMode"].description
    )
    root = Path(__file__).resolve().parents[1]
    config = tomllib.loads((root / ".streamlit" / "config.toml").read_text("utf-8"))
    assert config["client"]["toolbarMode"] == "viewer"
    launcher = (root / "desktop" / "launcher.py").read_text("utf-8")
    assert '"--client.toolbarMode=viewer"' in launcher


# ---------------------------------------------------------------------------
# No usage statistics and no first-run email prompt
# ---------------------------------------------------------------------------
def test_a_launch_turns_off_usage_stats_and_the_email_prompt(monkeypatch, tmp_path):
    argv = _launch_argv(monkeypatch, tmp_path, [])
    assert "--browser.gatherUsageStats=false" in argv
    assert "--server.showEmailPrompt=false" in argv
    # Headless would also stop Streamlit opening the app in the browser.
    assert not any(arg.startswith("--server.headless") for arg in argv)


@pytest.mark.parametrize(
    ("extra", "injected"),
    [
        (["--browser.gatherUsageStats=true"], "--browser.gatherUsageStats=false"),
        (["--browser.gatherUsageStats", "true"], "--browser.gatherUsageStats=false"),
        (["--server.showEmailPrompt=true"], "--server.showEmailPrompt=false"),
        (["--server.showEmailPrompt", "true"], "--server.showEmailPrompt=false"),
    ],
)
def test_a_stats_or_email_flag_the_user_passes_wins(
    monkeypatch, tmp_path, extra, injected
):
    argv = _launch_argv(monkeypatch, tmp_path, extra)
    assert injected not in argv
    assert argv[-len(extra) :] == extra


def test_the_privacy_flags_are_set_on_every_launch_path():
    import tomllib
    from pathlib import Path

    from streamlit import config as st_config

    st_config.get_config_options()
    for option in ("browser.gatherUsageStats", "server.showEmailPrompt"):
        assert option in st_config._config_options_template
    root = Path(__file__).resolve().parents[1]
    config = tomllib.loads((root / ".streamlit" / "config.toml").read_text("utf-8"))
    assert config["browser"]["gatherUsageStats"] is False
    assert config["server"]["showEmailPrompt"] is False
    launcher = (root / "desktop" / "launcher.py").read_text("utf-8")
    assert '"--browser.gatherUsageStats=false"' in launcher
    # The desktop launcher goes through `launch_app`, which adds the rest.
    assert "launch_app(" in launcher


def test_a_first_launch_neither_prompts_nor_announces_usage_stats(tmp_path):
    """Streamlit's real CLI, on a machine it has never run on, with stdin
    closed: it must get as far as starting the server without asking for an
    email address or printing its usage-statistics notice."""
    import os
    import subprocess
    import sys
    import textwrap

    home = tmp_path / "home"
    home.mkdir()
    script = textwrap.dedent(
        """
        import streamlit.web.bootstrap as bootstrap

        bootstrap.run = lambda *args, **kwargs: print("SERVER STARTS")
        from scanpath_studio.cli import launch_app

        launch_app([])
        """
    )
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("STREAMLIT_")
    }
    env.update(HOME=str(home), USERPROFILE=str(home), PYTHONUNBUFFERED="1")
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    output = result.stdout + result.stderr
    assert "SERVER STARTS" in result.stdout, output
    assert "email" not in output.lower()
    assert "usage statistics" not in output.lower()
    assert not (home / ".streamlit" / "credentials.toml").exists()


def _health_tables(tmp_path):
    """A words + fixations pair with one 0 ms and one -40 ms fixation."""
    import pandas as pd

    words = pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t1"],
            "word_id": [0, 1],
            "word": ["a", "b"],
            "x": [100.0, 140.0],
            "y": [50.0, 50.0],
            "width": [40.0, 40.0],
            "height": [30.0, 30.0],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "x": [110.0, 150.0, 120.0],
            "y": [60.0, 60.0, 60.0],
            "duration": [0.0, -40.0, 200.0],
        }
    )
    words_path, fix_path = tmp_path / "ia.csv", tmp_path / "fix.csv"
    words.to_csv(words_path, index=False)
    fixations.to_csv(fix_path, index=False)
    return str(words_path), str(fix_path)


def test_check_reports_what_the_data_page_reports(tmp_path, capsys):
    words, fixations = _health_tables(tmp_path)
    cli.main(["check", "--words", words, "--fixations", fixations])
    out = capsys.readouterr().out
    assert "Data checks: 1 finding (" in out
    assert "Fixations lasting 0 ms or less" in out
    assert "2 of 3 rows in 1 trial" in out
    assert "1 zero" in out and "1 negative" in out
    assert "in the app:" in out


def test_check_json_is_the_api_table(tmp_path, capsys):
    import json

    words, fixations = _health_tables(tmp_path)
    cli.main(["check", "--words", words, "--fixations", fixations, "--json"])
    records = json.loads(capsys.readouterr().out)
    assert [r["check"] for r in records] == ["fixation_duration"]
    assert records[0]["rows"] == 2


def test_check_json_preserves_missing_and_infinite_coordinates(tmp_path, capsys):
    import json

    raw = tmp_path / "gaze.csv"
    raw.write_text(
        "participant_id,trial_id,x,y,timestamp_ms\n"
        "p1,t1,,5,0\np1,t1,inf,5,1\np1,t1,-inf,5,2\n",
        encoding="utf-8",
    )
    cli.main(["check", "--raw-gaze", str(raw), "--json"])
    records = json.loads(capsys.readouterr().out, parse_constant=pytest.fail)
    assert [row["x"] for row in records[0]["examples"]] == [
        None,
        "Infinity",
        "-Infinity",
    ]
    assert records[0]["rows"] == 3


def test_check_counts_every_demo_sample_and_reports_recorded_position_gaps(capsys):
    cli.main(["check", "--sample"])
    report = capsys.readouterr().out
    assert "[note] Raw-gaze samples" in report
    assert "32,759 of 1,286,082 rows in 30 trials" in report


def test_check_needs_an_input():
    with pytest.raises(SystemExit):
        cli.main(["check"])
    with pytest.raises(SystemExit):
        cli.main(["check", "--sample", "--words", "w.csv"])


def test_style_spec_reads_a_word_box_color():
    from scanpath_studio.cli import _parse_style_spec

    assert _parse_style_spec(["word_box_color=#abcdef"], "--style-a") == {
        "word_box_color": "#abcdef"
    }
    with pytest.raises(SystemExit):
        _parse_style_spec(["word_box_color=red"], "--style-a")


def test_version_command_names_the_build_and_install(capsys):
    from scanpath_studio.shared.build_info import (
        INSTALL_KINDS,
        build_info,
        install_kind,
    )

    cli.main(["version"])
    out = capsys.readouterr().out.splitlines()
    assert out[0] == f"scanpath-studio {__version__}"
    assert out[1] == f"Channel:    {build_info().channel.title()}"
    assert out[2] == f"Build:      {build_info().describe()}"
    assert out[3] == f"Installed:  {INSTALL_KINDS[install_kind()]}"
    assert len(out) == 4  # no --check, no network


def test_version_check_prints_the_answer(capsys, monkeypatch):
    from scanpath_studio.shared import updates

    release = updates.Release(
        "99.0.0",
        "v99.0.0",
        "2026-10-09T10:00:00Z",
        "https://github.com/lacclab/scanpath-studio/releases/tag/v99.0.0",
    )
    monkeypatch.setattr(updates, "latest_release", lambda timeout=5.0: release)
    cli.main(["version", "--check"])
    out = capsys.readouterr().out
    assert "v99.0.0 is out (released 9 Oct 2026)" in out
    assert "Update:     " in out
    assert (
        "What's new: https://github.com/lacclab/scanpath-studio/releases/tag/v99.0.0"
        in out
    )


def test_version_check_waits_as_long_as_it_is_told(capsys, monkeypatch):
    from scanpath_studio.shared import updates

    waited = []

    def latest(timeout=5.0):
        waited.append(timeout)
        return updates.Release("99.0.0", "v99.0.0", "2026-10-09T10:00:00Z", "u")

    monkeypatch.setattr(updates, "latest_release", latest)
    cli.main(["version", "--check", "--timeout", "2"])
    cli.main(["version", "--check"])
    assert waited == [2.0, 5.0]


def test_a_failed_version_check_exits_1(capsys, monkeypatch):
    from scanpath_studio.shared import updates

    def offline(timeout=5.0):
        raise updates.UpdateCheckError(
            "Couldn't reach GitHub to check — are you offline?"
        )

    monkeypatch.setattr(updates, "latest_release", offline)
    with pytest.raises(SystemExit) as exited:
        cli.main(["version", "--check"])
    assert exited.value.code == 1
    assert "offline" in capsys.readouterr().err


def test_version_is_a_listed_command(capsys):
    cli.main(["--help"])
    assert "scanpath-studio version [--check]" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("rows", "read", "eligible", "message"),
    [
        ("", 0, 0, "header and no data rows"),
        ("p1,,100,200,120\n", 1, 0, "missing ID in trial_id"),
        ("p1,t1,100,200,120\n", 1, 1, "every check passed"),
    ],
)
def test_check_distinguishes_empty_unkeyed_and_clean_rows(
    tmp_path, capsys, rows, read, eligible, message
):
    import json

    source = tmp_path / "fixations.csv"
    source.write_text("participant_id,trial_id,x,y,duration_ms\n" + rows)
    args = ["check", "--fixations", str(source)]
    cli.main(args)
    report = capsys.readouterr().out
    assert message in report
    if not eligible:
        assert "no rows were checked" in report and "every check passed" not in report
    cli.main([*args, "--json-report"])
    report = json.loads(capsys.readouterr().out)
    counts = report["tables"]["fixations"]
    assert (counts["read"], counts["eligible"], counts["checked"]) == (
        read,
        eligible,
        eligible,
    )
    assert counts["missing_id_columns"] == (["trial_id"] if read > eligible else [])
    cli.main([*args, "--json"])
    assert json.loads(capsys.readouterr().out) == report["findings"] == []


def test_picked_items_are_refused_for_a_set_of_screens(tmp_path):
    """Their numbers name one screen's items, so a set of screens is refused
    by name, not by the first screen without them."""
    output = str(tmp_path / "out.html")
    for screens in (["--all-screens"], ["--screens", "Paragraph"]):
        with pytest.raises(SystemExit, match="Render that screen with --screen"):
            cli.main(
                ["render", "--sample", *screens]
                + ["--selected-fixations", "15", "-o", output]
            )
