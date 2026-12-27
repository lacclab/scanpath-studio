"""Compare mode draws each reading's raw gaze under its scanpath."""

from __future__ import annotations

import numpy as np
import pytest

import scanpath_studio.api as sps
from scanpath_studio import cli
from scanpath_studio.figures.compared_readings import ComparedReading, ReadingFiles
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.figure_style import compare_palette_color
from scanpath_studio.ui.tabs import _raw_gaze_missing_note

PID = "l37_273"
A = (PID, "l37_273_2_2_2_Adv")
B = (PID, "l37_273_2_1_1_Ele")


@pytest.fixture(scope="module")
def demo():
    """The demo's paragraph screens, so each reading draws all of its samples."""
    words, fixations = sps.load_sample_data(names="canonical")
    raw = sps.load_sample_raw_gaze(names="canonical")
    return tuple(f[f["screen_id"] == "Paragraph"] for f in (words, fixations, raw))


def _raw_traces(fig):
    return [t for t in fig.data if t.name and t.name.endswith("raw gaze")]


@pytest.mark.parametrize("layout", ["overlay", "side_by_side", "stacked"])
def test_each_reading_draws_its_own_samples_in_its_colour(demo, layout):
    words, fixations, raw = demo
    fig = sps.compare_scanpaths(words, fixations, A, B, raw_gaze=raw, layout=layout)
    traces = _raw_traces(fig)
    assert len(traces) == 2
    for trace, reading in zip(traces, (A, B), strict=True):
        samples = raw.loc[raw["trial_id"] == reading[1]]
        np.testing.assert_array_equal(trace.x, samples["x"].to_numpy())
        np.testing.assert_array_equal(trace.y, samples["y"].to_numpy())
    # Each in its scanpath's own colour — the A/B cue — not one time ramp.
    assert [t.marker.color for t in traces] == [
        compare_palette_color(0),
        compare_palette_color(1),
    ]
    if layout != "overlay":
        assert [t.xaxis for t in traces] == ["x", "x2"]


def test_samples_sit_under_both_scanpaths_in_an_overlay(demo):
    words, fixations, raw = demo
    fig = sps.compare_scanpaths(words, fixations, A, B, raw_gaze=raw)
    names = [t.name or "" for t in fig.data]
    raw_at = [i for i, n in enumerate(names) if n.endswith("raw gaze")]
    first_scanpath = min(
        i for i, t in enumerate(fig.data) if t.legendgroup and i not in raw_at
    )
    assert max(raw_at) < first_scanpath


def test_comparison_never_shares_unscreened_samples_between_pages():
    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data

    words, fix = make_multipart_synthetic_data()
    reading = tuple(fix[["participant_id", "trial_id"]].iloc[0])
    raw = fix[["participant_id", "trial_id", "x", "y", "timestamp_ms"]]
    fig = sps.compare_scanpaths(
        words,
        fix,
        reading,
        reading,
        screen="intro",
        screen_b="question",
        raw_gaze=raw,
        layout="side_by_side",
    )
    assert not _raw_traces(fig)


def test_the_size_and_opacity_settings_apply(demo):
    words, fixations, raw = demo
    fig = sps.compare_scanpaths(
        words,
        fixations,
        A,
        B,
        raw_gaze=raw,
        raw_gaze_marker_size=7.0,
        raw_gaze_opacity=0.3,
    )
    traces = _raw_traces(fig)
    assert len(traces) == 2
    for trace in traces:
        assert trace.marker.size == 7.0
        assert trace.marker.opacity == 0.3


def test_the_layer_can_be_switched_off(demo):
    words, fixations, raw = demo
    fig = sps.compare_scanpaths(
        words, fixations, A, B, raw_gaze=raw, show_raw_gaze=False
    )
    assert not _raw_traces(fig)


def test_a_trial_compared_with_itself_draws_its_samples_twice(demo):
    words, fixations, raw = demo
    fig = sps.compare_scanpaths(words, fixations, A, A, raw_gaze=raw)
    traces = _raw_traces(fig)
    count = (raw["trial_id"] == A[1]).sum()
    assert [len(t.x) for t in traces] == [count, count]


def test_a_second_dataset_takes_its_own_samples(demo):
    words, fixations, raw = demo
    common = dict(words_b=words, fixations_b=fixations, layout="side_by_side")
    only_a = sps.compare_scanpaths(words, fixations, A, A, raw_gaze=raw, **common)
    assert len(_raw_traces(only_a)) == 1
    both = sps.compare_scanpaths(
        words, fixations, A, A, raw_gaze=raw, raw_gaze_b=raw, **common
    )
    assert len(_raw_traces(both)) == 2


def test_the_cli_draws_raw_gaze_in_a_comparison(tmp_path, capsys):
    out = tmp_path / "compare.html"
    cli.main(
        [
            "render",
            "--sample",
            "--sample-raw-gaze",
            "-p",
            A[0],
            "-t",
            A[1],
            "--compare-participant",
            B[0],
            "--compare-trial",
            B[1],
            "-o",
            str(out),
        ]
    )
    assert "raw gaze" in out.read_text()
    assert "no raw-gaze layer" not in capsys.readouterr().err


def test_compare_raw_gaze_alone_is_a_samples_only_b(tmp_path, demo, monkeypatch):
    """B from a samples-only recording: its samples drawn, and no scanpath."""
    _, _, raw = demo
    gaze = tmp_path / "gaze.csv"
    raw.loc[raw["trial_id"] == B[1]].to_csv(gaze, index=False)
    out = tmp_path / "out.html"
    built = []
    real = sps.compare_scanpaths
    monkeypatch.setattr(
        sps,
        "compare_scanpaths",
        lambda *a, **k: built.append(real(*a, **k)) or built[-1],
    )
    cli.main(
        [
            "render",
            "--sample",
            "-p",
            A[0],
            "-t",
            A[1],
            "--compare-participant",
            B[0],
            "--compare-trial",
            B[1],
            "--compare-raw-gaze",
            str(gaze),
            "--compare-layout",
            "side-by-side",
            "-o",
            str(out),
        ]
    )
    (fig,) = built
    in_b = [t.name or "" for t in fig.data if t.xaxis == "x2"]
    assert any(name.endswith("raw gaze") for name in in_b)
    assert not any("saccade" in name for name in in_b)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        (True, True, ""),
        (True, False, "Raw gaze not available for scanpath B."),
        (False, True, "Raw gaze not available for scanpath A."),
        (False, False, "Raw gaze not available for either trial."),
    ],
)
def test_the_missing_samples_note_names_the_reading(a, b, expected):
    assert (
        _raw_gaze_missing_note(
            shown=True, trial_has_raw_gaze=a, comparing=True, compare_has_raw_gaze=b
        )
        == expected
    )


def test_the_note_outside_compare_names_this_trial():
    assert _raw_gaze_missing_note(shown=False, trial_has_raw_gaze=False) == ""
    # tests/test_raw_gaze_provenance.py pins the wording.
    assert "this trial" in _raw_gaze_missing_note(shown=True, trial_has_raw_gaze=False)


def test_compare_raw_gaze_needs_compare_with(tmp_path):
    with pytest.raises(SystemExit, match="pass --compare-participant"):
        cli.main(
            [
                "render",
                "--sample",
                "--compare-raw-gaze",
                str(tmp_path / "gaze.csv"),
                "-o",
                str(tmp_path / "out.html"),
            ]
        )


def test_a_snippet_whose_samples_are_all_bs_loads_none_for_a():
    from scanpath_studio.figures import code_snippet as cs

    state = cs.ViewRequest(
        mode=Mode.COMPARISON,
        settings={**sps.figure_options("comparison"), "show_raw_gaze": True},
        participant="p1",
        trial="t1",
        compare=cs.Comparison(
            b=ComparedReading(
                participant="p2",
                trial="t2",
                dataset="Lab B",
                files=ReadingFiles(raw_gaze=("b.csv",)),
            ),
            primary_raw_gaze=False,
        ),
    )
    code = cs.reproduction_code(cs.SnippetSource(kind=cs.SOURCE_DEMO), state)
    assert "raw_gaze = " not in code.python
    assert "raw_gaze_b = sps.load_raw_gaze('b.csv')" in code.python
    assert "--sample-raw-gaze" not in code.cli
    assert "--compare-raw-gaze b.csv" in code.cli
