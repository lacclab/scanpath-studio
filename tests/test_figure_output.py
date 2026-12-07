"""`figure_output` reads one file and its size options for `save_figure` and
`render`, so each refusal is checked here once, in both spellings."""

import re

import pytest

from scanpath_studio import api, cli
from scanpath_studio.figure_output import (
    IMAGE_SCALE,
    PUBLICATION_WIDTH_MM,
    VIDEO_SCALE,
    Image,
    Interactive,
    PanelProof,
    PrintImage,
    Publication,
    Video,
    figure_output,
)


def _flag(name: str) -> str:
    return "--" + name.replace("_", "-")


@pytest.mark.parametrize(
    ("path", "options", "expected"),
    [
        ("f.html", {"width": 900}, Interactive()),
        (
            "f.PNG",
            {},
            Image(fmt="png", width=None, height=None, scale=IMAGE_SCALE, compact=False),
        ),
        (
            "f.svg",
            {"width": 640, "height": 480, "scale": 1.5},
            Image(fmt="svg", width=640, height=480, scale=1.5, compact=False),
        ),
        (
            "f.png",
            {"width_in": 7.0, "dpi": 600, "compact_png": True},
            PrintImage(
                print_width=7.0,
                unit="in",
                dpi=600,
                width=None,
                height=None,
                compact=True,
            ),
        ),
        ("f.gif", {}, Video(fmt="gif", scale=VIDEO_SCALE, max_frames=None)),
        (
            "f.mp4",
            {"scale": 0.5, "max_frames": 120},
            Video(fmt="mp4", scale=0.5, max_frames=120),
        ),
        ("f.svg", {"proof_width_mm": 180.0}, PanelProof(width_mm=180.0)),
        (
            "f.publication.json",
            {},
            Publication(width_mm=PUBLICATION_WIDTH_MM, dpi=None),
        ),
        (
            "f.publication.html",
            {"width_in": 2.0, "dpi": 300},
            Publication(width_mm=50.8, dpi=300),
        ),
    ],
)
def test_a_path_and_its_options_name_one_file(path, options, expected):
    assert figure_output(path, **options) == expected


@pytest.mark.parametrize(
    ("path", "options", "words"),
    [
        ("f.docx", {}, "not '.docx'"),
        ("f.png", {"width_mm": 80.0, "width_in": 3.0}, "or {width_in}, not both"),
        ("f.svg", {"compact_png": True}, "{compact_png} compresses a PNG"),
        ("f.html", {"max_frames": 10}, "{max_frames} caps"),
        ("f.png", {"dpi": 300}, "{dpi} is the resolution of a print width"),
        ("f.svg", {"width_mm": 80.0}, "{width_mm} / {width_in} size a PNG"),
        ("f.gif", {"width": 800}, "set {scale} instead of {width}"),
        (
            "f.png",
            {"proof_width_mm": 180.0},
            "{proof_width_mm} writes a comparison SVG",
        ),
        (
            "f.svg",
            {"proof_width_mm": 180.0, "scale": 2.0},
            "from {proof_width_mm} alone",
        ),
        ("f.svg", {"proof_width_mm": 0.5}, "{proof_width_mm} must be 1 to 2000 mm"),
        ("f.publication.json", {"scale": 2.0}, "{width_mm} or {width_in} to size"),
        ("f.gif", {"max_frames": 0}, "{max_frames} must be 1 or more"),
    ],
)
@pytest.mark.parametrize("spell", [str, _flag])
def test_each_conflict_is_refused_in_the_callers_spelling(path, options, words, spell):
    names = ("width_mm", "width_in", "compact_png", "max_frames", "dpi", "scale")
    expected = words.format(
        **{name: spell(name) for name in (*names, "width", "proof_width_mm")}
    )
    with pytest.raises(ValueError, match=re.escape(expected)):
        figure_output(path, spell=spell, **options)


def _render(monkeypatch, argv: list[str]) -> list[tuple[str, dict]]:
    """``render --sample`` with `save_figure` captured: ``(path, kwargs)`` per file."""
    seen = []

    def capture(_fig, path, **kwargs):
        seen.append((str(path), kwargs))
        return path

    monkeypatch.setattr(api, "save_figure", capture)
    cli.main(["render", "--sample", *argv])
    return seen


def test_render_writes_a_replay_as_each_replay_format(monkeypatch):
    for name in (
        "r.html",
        "r.gif",
        "r.mp4",
        "r.publication.json",
        "r.publication.html",
    ):
        assert _render(monkeypatch, ["--animate", "-o", name])[0][0] == name


def test_render_refuses_a_proof_width_beside_another_size_before_loading(
    monkeypatch, capsys
):
    def no_load(*_args, **_kwargs):
        raise AssertionError("the data loaded before the flags were checked")

    monkeypatch.setattr(api, "load_sample_data", no_load)
    compare = ["--compare-participant", "a", "--compare-trial", "b"]
    for extra in (["--width", "800"], ["--dpi", "300"], ["--scale", "3"]):
        with pytest.raises(SystemExit):
            cli.main(
                ["render", "--sample", *compare, "--compare-layout", "side-by-side"]
                + ["--proof-width-mm", "100", *extra, "-o", "x.svg"]
            )
        assert "from --proof-width-mm alone" in capsys.readouterr().err


def test_print_code_carries_the_frame_cap(monkeypatch, capsys):
    argv = ["--animate", "--max-frames", "12", "--print-code", "both", "-o", "r.gif"]
    _render(monkeypatch, argv)
    out = capsys.readouterr().out
    assert "max_frames=12" in out
    assert "--max-frames 12" in out


def test_open_refuses_the_frame_cap_it_cannot_carry(capsys):
    with pytest.raises(SystemExit):
        cli.main(["open", "D", "--animate", "--max-frames", "12", "--print"])
    assert "--max-frames" in capsys.readouterr().err
