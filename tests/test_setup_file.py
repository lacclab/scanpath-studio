"""A setup saved with the import screen's Download setup file, read outside the
app: ``setup_file=`` on the loaders and ``add_dataset``, ``--setup-file`` on the
CLI, and ``merge_character_boxes=`` / ``--merge-character-boxes``, the step a
setup file can carry."""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pandas as pd
import pytest

import scanpath_studio.api as sps
import scanpath_studio.figures.code_snippet as cs
from scanpath_studio import cli
from scanpath_studio.dataio import persistence
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.mapping_document import MappingDocument
from scanpath_studio.dataio.setup_file import read_setup_file

SAMPLE = Path(sps.__file__).parent / "sample_data" / "coauthor"
#: The import screen's line for a participant named in each fixations file.
PARTICIPANT_LINE = {
    "table": "Fixations",
    "column": "source_file",
    "mode": "Extract with a regex",
    "pattern": r"(?P<participant>.+)_fixations$",
    "lower": False,
}


def _write(path: Path, config: dict) -> Path:
    path.write_text(json.dumps(config))
    return path


@pytest.fixture
def per_participant(tmp_path: Path) -> Path:
    """Two participants' fixations, each named only in its file name, with a
    second duration column and a pupil size."""
    folder = tmp_path / "fixations"
    folder.mkdir()
    for index, participant in enumerate(("User 1", "User 2")):
        (folder / f"{participant}_fixations.csv").write_text(
            f"trial,x,y,duration,duration_b,pupil\nt{index},100,200,250,25,3.1\n"
        )
    return folder / "*.csv"


@pytest.fixture
def characters(tmp_path: Path) -> Path:
    """A Words table of one box per character: two words of two each."""
    path = tmp_path / "chars.csv"
    path.write_text(
        "trial,word_id,text,x,y,width,height\n"
        "t1,1,你,80,190,20,20\nt1,1,好,100,190,20,20\n"
        "t1,2,世,140,190,20,20\nt1,2,界,160,190,20,20\n"
    )
    return path


# -- reading the file ---------------------------------------------------------


def test_the_sample_setup_loads_the_tables_as_its_mapping_does():
    setup = read_setup_file(SAMPLE / "setup.json")
    assert setup.recording is not None
    assert (setup.recording.canvas_width, setup.recording.canvas_height) == (640, 360)
    words, fixations = SAMPLE / "words.csv", SAMPLE / "fixations.csv"
    loaded = sps.load_scanpath_data(words, fixations, setup_file=SAMPLE / "setup.json")
    mapping = json.loads((SAMPLE / "setup.json").read_text())["column_mapping"]
    tables = MappingDocument.read(mapping).tables
    by_hand = sps.load_scanpath_data(
        words,
        fixations,
        word_schema={
            k: v for k, v in tables[TableKind.WORDS].items() if k != "box_format"
        },
        fixation_schema=tables[TableKind.FIXATIONS],
    )
    pd.testing.assert_frame_equal(loaded.words, by_hand.words)
    pd.testing.assert_frame_equal(loaded.fixations, by_hand.fixations)


def test_a_mapping_given_wins_and_fields_left_out_are_detected(
    tmp_path, per_participant
):
    setup = _write(
        tmp_path / "setup.json",
        {"column_mapping": {"col_map_fix_duration": "duration_b"}},
    )
    from_file = sps.load_scanpath_data(
        fixations=per_participant, setup_file=setup, names="canonical"
    )
    assert from_file.fixations["duration_ms"].tolist() == [25, 25]
    given = sps.load_scanpath_data(
        fixations=per_participant,
        setup_file=setup,
        fixation_schema=sps.propose_schema(per_participant, "fixations"),
        names="canonical",
    )
    assert given.fixations["duration_ms"].tolist() == [250, 250]


def test_the_setups_derive_lines_and_kept_fields_apply(tmp_path, per_participant):
    setup = _write(
        tmp_path / "setup.json",
        {
            "filename_derive": {
                "applied": [PARTICIPANT_LINE],
                "widgets": {"wizard_filename_split": True},
            },
            "keep_and_filter": {"wizard_keep_by_table": {"col_map_fix": ["pupil"]}},
        },
    )
    fixations = sps.load_scanpath_data(fixations=per_participant, setup_file=setup)[1]
    assert set(fixations["participant"]) == {"User 1", "User 2"}
    assert "pupil" in fixations.columns


def test_derive_lines_saved_switched_off_are_not_applied(tmp_path, per_participant):
    setup = _write(
        tmp_path / "setup.json",
        {
            "filename_derive": {
                "applied": [PARTICIPANT_LINE],
                "widgets": {"wizard_filename_split": False},
            }
        },
    )
    assert read_setup_file(setup).derive == ()


def test_the_setups_lines_run_before_derive(tmp_path, per_participant):
    split = {"table": "Fixations", "mode": "Split on a delimiter", "delimiter": "_"}
    setup = _write(tmp_path / "setup.json", {"filename_derive": {"applied": [split]}})
    fixations = sps.load_scanpath_data(
        fixations=per_participant,
        setup_file=setup,
        derive={"column": "source_file_1", "pattern": "(?P<participant>.+)"},
    )[1]
    assert set(fixations["participant"]) == {"User 1", "User 2"}


def test_a_saved_line_for_a_column_the_table_lacks_warns(tmp_path, per_participant):
    line = {**PARTICIPANT_LINE, "column": "session"}
    setup = _write(tmp_path / "setup.json", {"filename_derive": {"applied": [line]}})
    with pytest.warns(UserWarning, match="'session' in the fixations table"):
        sps.load_scanpath_data(fixations=per_participant, setup_file=setup)


@pytest.mark.parametrize(
    ("content", "error", "message"),
    [
        ("not json", ValueError, "not JSON"),
        ('{"theme": "dark"}', ValueError, "No saved setup"),
        (None, FileNotFoundError, None),
    ],
)
def test_a_file_that_is_no_setup_is_refused(tmp_path, content, error, message):
    path = tmp_path / "setup.json"
    if content is not None:
        path.write_text(content)
    with pytest.raises(error, match=message):
        read_setup_file(path)


def test_a_settings_files_screen_fills_the_recording_setup():
    setup = read_setup_file(
        {
            "experimental_setup": {"monitor_width_mm": 500.0},
            "canvas_px": {"width": 1280, "height": 1024},
        }
    )
    assert setup.recording is not None
    assert (setup.recording.canvas_width, setup.recording.canvas_height) == (
        1280,
        1024,
    )


def test_edges_keep_only_the_edge_coordinates():
    frame = pd.DataFrame(
        columns=["trial", "word_id", "text", "x", "y", "width", "height", "x0"]
    )
    setup = read_setup_file(
        {
            "column_mapping": {
                "col_map_words_box_format": "Edges",
                "col_map_words_left": "x0",
            }
        }
    )
    schema = setup.mapped(TableKind.WORDS, frame)
    assert schema is not None
    assert schema["left"] == "x0"
    assert schema["x"] is None and schema["width"] is None
    assert "box_format" not in schema


# -- merging character boxes ---------------------------------------------------


def test_merge_character_boxes_makes_one_box_per_word(tmp_path, characters):
    words = sps.load_scanpath_data(characters, merge_character_boxes=True).words
    assert words["x"].tolist() == [80, 140]
    assert words["width"].tolist() == [40, 40]
    setup = _write(tmp_path / "setup.json", {"steps": ["aggregate_char_boxes"]})
    from_file = sps.load_scanpath_data(characters, setup_file=setup).words
    pd.testing.assert_frame_equal(from_file, words)
    assert len(sps.load_scanpath_data(characters).words) == 4


# -- the CLI ------------------------------------------------------------------


def test_render_reads_the_setup_file(tmp_path, per_participant, capsys):
    setup = _write(
        tmp_path / "setup.json", {"filename_derive": {"applied": [PARTICIPANT_LINE]}}
    )
    cli.main(
        [
            "render",
            "--fixations",
            str(per_participant),
            "--setup-file",
            str(setup),
            "--list-trials",
        ]
    )
    listed = capsys.readouterr().out
    assert "User 1" in listed and "User 2" in listed


def test_a_setup_file_flag_that_is_no_setup_is_an_argument_error(tmp_path, capsys):
    path = _write(tmp_path / "theme.json", {"theme": "dark"})
    with pytest.raises(SystemExit):
        cli.main(["render", "--sample", "--setup-file", str(path), "--list-trials"])
    assert "No saved setup" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["render", "--sample", "--merge-character-boxes"], "--merge-character"),
        (["check", "--sample", "--merge-character-boxes"], "--merge-character"),
    ],
)
def test_flags_that_read_your_own_files_are_refused_beside_a_bundled_one(argv, message):
    with pytest.raises(SystemExit, match=message):
        cli.main([*argv, "--list-trials"] if argv[0] == "render" else argv)


@pytest.mark.parametrize("command", ["render", "add"])
def test_merge_without_words_is_refused(per_participant, command):
    head = [command] if command == "render" else [command, "Pilot"]
    tail = ["--list-trials"] if command == "render" else []
    with pytest.raises(SystemExit, match="pass --words"):
        cli.main(
            [
                *head,
                "--fixations",
                str(per_participant),
                "--merge-character-boxes",
                *tail,
            ]
        )


def test_a_recipe_has_no_setup_file_flag(tmp_path, characters, capsys):
    setup = _write(tmp_path / "setup.json", {"steps": []})
    with pytest.raises(SystemExit):
        cli.main(
            [
                "recipe",
                str(tmp_path / "missing.recipe.json"),
                "--words",
                str(characters),
                "--setup-file",
                str(setup),
                "-o",
                str(tmp_path / "out.csv"),
            ]
        )
    assert "unrecognized arguments: --setup-file" in capsys.readouterr().err


def test_the_setup_files_screen_is_the_canvas_of_your_own_tables(tmp_path):
    setup = _write(
        tmp_path / "setup.json",
        {"experimental_setup": {"canvas_width": 800, "canvas_height": 600}},
    )
    parser = cli._render_parser()
    own = parser.parse_args(["--words", "w.csv", "--setup-file", str(setup)])
    assert cli._setup_canvas(own) == (800, 600)
    bundled = parser.parse_args(["--sample", "--setup-file", str(setup)])
    assert cli._setup_canvas(bundled) is None


def test_a_setup_that_states_no_screen_leaves_it_to_the_data():
    setup = read_setup_file({"experimental_setup": {"monitor_width_mm": 600.0}})
    assert setup.recording is None


def test_merged_boxes_are_matched_to_the_manifests_screens(tmp_path):
    words = tmp_path / "chars.csv"
    words.write_text(
        "participant,trial,word_id,text,x,y,width,height,page\n"
        "p1,t1,1,你,80,190,20,20,a\np1,t1,1,好,100,190,20,20,a\n"
        "p1,t1,2,世,140,190,20,20,b\np1,t1,2,界,160,190,20,20,b\n"
    )
    manifest = {
        "trials": [
            {
                "participant_id": "p1",
                "trial_id": "t1",
                "parts": [
                    {"screen_id": "A", "screen_index": 1, "words": {"page": "a"}},
                    {"screen_id": "B", "screen_index": 2, "words": {"page": "b"}},
                ],
            }
        ]
    }
    loaded = sps.load_scanpath_data(
        words,
        merge_character_boxes=True,
        trial_screens_manifest=manifest,
        names="canonical",
    ).words
    assert loaded["x"].tolist() == [80, 140]
    assert loaded["screen_id"].tolist() == ["A", "B"]


# -- a dataset added from a script, and Share → Code --------------------------


@pytest.fixture
def cache_dir(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "cache"
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    return root


def test_an_added_dataset_keeps_the_setups_merge_and_screen(
    cache_dir, tmp_path, characters
):
    from scanpath_studio.dataio.source_tables import kept_upload

    setup = _write(
        tmp_path / "setup.json",
        {
            "steps": ["aggregate_char_boxes"],
            "experimental_setup": {"canvas_width": 800, "canvas_height": 600},
        },
    )
    sps.add_dataset("Characters", characters, setup_file=setup)
    session: dict = {}
    assert persistence.restore_state(session, cache_dir)
    entry = session["_datasets"]["Characters"]
    assert len(entry["words"]) == 2
    assert (entry["setup"]["canvas_width"], entry["setup"]["canvas_height"]) == (
        800,
        600,
    )
    recipe = entry["source_recipe"]
    assert recipe["steps"] == ["aggregate_char_boxes"]
    kept = kept_upload(entry)
    assert kept is not None and kept.aggregate_char_boxes

    # Share → Code merges the boxes itself, so says nothing about it.
    source = cs.upload_source("Characters", recipe, words=True, fixations=False)
    assert "merged character boxes" not in source.note
    python = "\n".join(cs._upload_python(source))
    assert "merge_character_boxes=True" in python
    python = python.replace(repr(cs.UPLOAD_WORDS_PLACEHOLDER), repr(str(characters)))
    namespace: dict = {"sps": sps}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        exec(compile(python, "<snippet>", "exec"), namespace)  # noqa: S102
    assert len(namespace["words"]) == 2
    assert "--merge-character-boxes" in cs._upload_cli(source)


def test_fractions_of_the_screen_scale_to_the_setups_screen(tmp_path):
    fixations = tmp_path / "gazepoint.csv"
    fixations.write_text("trial,FPOGX,FPOGY,FPOGD\nt1,0.5,0.5,0.25\nt1,0.25,0.75,0.2\n")
    setup = _write(
        tmp_path / "setup.json",
        {"experimental_setup": {"canvas_width": 800, "canvas_height": 600}},
    )
    loaded = sps.load_scanpath_data(
        fixations=fixations, setup_file=setup, names="canonical"
    ).fixations
    assert loaded["x"].tolist() == [400, 200]
    assert loaded["y"].tolist() == [300, 450]
