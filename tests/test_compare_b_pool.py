"""Scanpath B's pool is every reading any of its tables has, as A's is.

`tabs._narrow_secondary` narrows B's words and fixations by B's filters and
its samples with them, then lists the readings any of the three still has —
so a reading B recorded as samples alone is offered for B and survives a
filter that keeps its reader.
"""

from __future__ import annotations

import pandas as pd

from scanpath_studio import api
from scanpath_studio.dataio.experimental_setup import SetupSnapshot
from scanpath_studio.dataio.trial_filters import Participants, TrialFilters
from scanpath_studio.ui import tabs
from scanpath_studio.ui.data_source import SecondaryDataset


def _source() -> SecondaryDataset:
    """Reader r1's t1 has every table, t2 only samples; reader r2's t1 has
    fixations alone."""
    words, fixations = api.load_scanpath_data(
        pd.DataFrame(
            {
                "participant_id": ["r1"],
                "trial_id": ["t1"],
                "word_id": [1],
                "text": ["hello"],
                "x": [0.0],
                "y": [0.0],
                "width": [80.0],
                "height": [20.0],
            }
        ),
        pd.DataFrame(
            {
                "participant_id": ["r1", "r2"],
                "trial_id": ["t1", "t1"],
                "x": [5.0, 6.0],
                "y": [5.0, 6.0],
                "duration_ms": [100, 120],
            }
        ),
        names="canonical",
    )
    raw_gaze = api.load_raw_gaze(
        pd.DataFrame(
            {
                "participant_id": ["r1", "r1", "r2"],
                "trial_id": ["t1", "t2", "t2"],
                "timestamp_ms": [0.0, 0.0, 0.0],
                "x": [1.0, 2.0, 3.0],
                "y": [1.0, 2.0, 3.0],
            }
        ),
        names="canonical",
    )
    return SecondaryDataset(
        name="B",
        words=words,
        fixations=fixations,
        combos=pd.DataFrame(),
        setup=SetupSnapshot(),
        raw_gaze=raw_gaze,
    )


def _readings(frame: pd.DataFrame | None) -> set[tuple[str, str]]:
    if frame is None:
        return set()
    return set(zip(frame["participant_id"].astype(str), frame["trial_id"].astype(str)))


def _by_reader(reader: str) -> TrialFilters:
    return TrialFilters(
        filters=(
            Participants(readers=(reader,), widget_keys=("cmpfilter_participants",)),
        )
    )


def test_a_participant_filter_keeps_that_readers_samples_only_reading():
    narrowed = tabs._narrow_secondary(_source(), _by_reader("r1"))
    assert _readings(narrowed.combos) == {("r1", "t1"), ("r1", "t2")}
    assert _readings(narrowed.raw_gaze) == {("r1", "t1"), ("r1", "t2")}
    assert _readings(narrowed.fixations) == {("r1", "t1")}


def test_the_other_readers_samples_leave_with_them():
    narrowed = tabs._narrow_secondary(_source(), _by_reader("r2"))
    assert _readings(narrowed.combos) == {("r2", "t1"), ("r2", "t2")}
    assert _readings(narrowed.raw_gaze) == {("r2", "t2")}
    assert narrowed.words.empty


def test_a_snippet_finds_a_samples_only_b_with_the_layer_off():
    """B only A's samples have is looked up in them, so the recipe loads them
    and keeps the layer off, as the figure on screen has it."""
    from scanpath_studio.figures import code_snippet as cs
    from scanpath_studio.figures.figure_mode import Mode

    state = cs.ViewRequest(
        mode=Mode.COMPARISON,
        settings={**api.figure_options("comparison"), "show_raw_gaze": False},
        participant="r1",
        trial="t1",
        compare=cs.Comparison(
            b=cs.ComparedReading(participant="r1", trial="t2", found_in_samples=True)
        ),
    )
    code = cs.reproduction_code(cs.SnippetSource(kind=cs.SOURCE_DEMO), state)
    assert "raw_gaze=raw_gaze" in code.python
    assert "show_raw_gaze=False" in code.python
    assert "--sample-raw-gaze" in code.cli
    assert "--no-show-raw-gaze" in code.cli


def test_the_recipe_draws_the_samples_only_b_it_names():
    """The reproduced call finds B and draws it without the layer."""
    source = _source()
    fig = api.compare_scanpaths(
        source.words,
        source.fixations,
        ("r1", "t1"),
        ("r1", "t2"),
        raw_gaze=source.raw_gaze,
        show_raw_gaze=False,
        layout="side_by_side",
    )
    assert not [t for t in fig.data if (t.name or "").endswith("raw gaze")]


def test_raw_gaze_b_alone_is_a_dataset_of_its_own():
    """B's samples alone name another dataset's reading: never A's rows."""
    source = _source()
    samples = source.raw_gaze
    fig = api.compare_scanpaths(
        source.words,
        source.fixations,
        ("r1", "t1"),
        ("r1", "t1"),
        raw_gaze_b=samples,
        dataset_b="Lab B",
        layout="side_by_side",
    )
    in_b = [t.name or "" for t in fig.data if t.xaxis == "x2"]
    assert in_b and all("Lab B" in name for name in in_b), in_b


def test_print_code_finds_a_b_only_the_samples_have(tmp_path, capsys):
    """`render --print-code` cannot know B's tables, so its recipe loads the
    samples it named and keeps the layer off; the recipe then finds B."""
    from scanpath_studio import cli

    source = _source()
    paths = {}
    for name, frame in (
        ("words", source.words),
        ("fixations", source.fixations),
        ("raw_gaze", source.raw_gaze),
    ):
        paths[name] = tmp_path / f"{name}.csv"
        frame.to_csv(paths[name], index=False)
    cli.main(
        [
            "render",
            "--words",
            str(paths["words"]),
            "--fixations",
            str(paths["fixations"]),
            "--raw-gaze",
            str(paths["raw_gaze"]),
            "--no-show-raw-gaze",
            "-p",
            "r1",
            "-t",
            "t1",
            "--compare-participant",
            "r1",
            "--compare-trial",
            "t2",
            "--compare-layout",
            "side-by-side",
            "--print-code",
            "python",
            "-o",
            str(tmp_path / "out.html"),
        ]
    )
    recipe = capsys.readouterr().out
    assert "raw_gaze=raw_gaze" in recipe and "show_raw_gaze=False" in recipe
    # The recipe runs: B is found in the samples it loads.
    exec(compile(recipe, "<recipe>", "exec"), {})  # noqa: S102
