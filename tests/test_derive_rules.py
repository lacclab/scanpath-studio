"""Columns made from file names outside the import screen: ``derive=`` on the
loaders, ``--derive`` / ``--derive-split`` on the CLI, a dataset added from a
script, and Share → Code for a dataset whose mapping names derived columns."""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pandas as pd
import pytest

import scanpath_studio.api as sps
import scanpath_studio.code_snippet as cs
from scanpath_studio import cli, persistence
from scanpath_studio.data_fields import TableKind
from scanpath_studio.derive_rules import api_rule, parse_derive
from scanpath_studio.source_tables import REGEX_MODE, SPLIT_MODE

#: A pattern for one export per participant, named "<participant>_<table>".
PARTICIPANT = r"(?P<participant>.+)_(fixations|all_gaze)$"


@pytest.fixture
def per_participant(tmp_path: Path) -> dict[str, Path]:
    """Two participants' fixations and one's samples, each file named by its
    participant, as a Gazepoint export names them, and no participant column."""
    fixations = tmp_path / "fixations"
    gaze = tmp_path / "gaze"
    fixations.mkdir()
    gaze.mkdir()
    rows = "trial,x,y,duration\nt1,100,200,250\nt1,150,200,200\n"
    for participant in ("User 1", "User 2"):
        (fixations / f"{participant}_fixations.csv").write_text(rows)
    (gaze / "User 1_all_gaze.csv").write_text("trial,x,y\nt1,100,200\nt1,101,201\n")
    words = tmp_path / "words.csv"
    words.write_text(
        "trial,word_id,text,x,y,width,height\n"
        "t1,1,Hello,80,190,60,20\nt1,2,world,145,190,60,20\n"
    )
    return {"fixations": fixations / "*.csv", "gaze": gaze / "*.csv", "words": words}


def test_a_pattern_fills_the_participant_of_every_table(per_participant):
    fixations = sps.load_scanpath_data(
        fixations=per_participant["fixations"], derive=PARTICIPANT
    ).fixations
    assert sorted(fixations["participant"].unique()) == ["User 1", "User 2"]
    gaze = sps.load_raw_gaze(per_participant["gaze"], derive=PARTICIPANT)
    assert gaze["participant"].unique().tolist() == ["User 1"]
    # The mapping a script starts from names the derived column too.
    schema = sps.propose_schema(
        per_participant["fixations"], "fixations", derive=PARTICIPANT
    )
    assert schema["participant"] == "participant"


def test_a_pattern_for_every_table_passes_over_a_shared_words_file(per_participant):
    """One Words file for every reader, one fixations file per reader: the
    pattern for the fixations' file names matches nothing in the Words
    file's name, which keeps its own columns."""
    words, fixations = sps.load_scanpath_data(
        per_participant["words"],
        per_participant["fixations"],
        derive=r"(?P<participant>.+)_fixations",
        names="canonical",
    )
    assert set(fixations["participant_id"]) == {"User 1", "User 2"}
    assert set(words["text"]) == {"Hello", "world"}
    # A rule for the Words table alone must match its file name.
    with pytest.raises(ValueError, match="matches none of the words table"):
        sps.load_scanpath_data(
            per_participant["words"],
            per_participant["fixations"],
            derive={"table": "words", "pattern": r"(?P<participant>.+)_fixations"},
        )


def test_an_explicit_mapping_gets_its_empty_ids_filled(per_participant):
    """As **Apply** fills the screen's own mapping: a field the mapping leaves
    out or empty takes the derived column named like it."""
    schema = {"trial": "trial", "x": "x", "y": "y", "duration": "duration"}
    fixations = sps.load_scanpath_data(
        fixations=per_participant["fixations"],
        fix_schema=schema,
        derive=PARTICIPANT,
        names="canonical",
    ).fixations
    assert set(fixations["participant_id"]) == {"User 1", "User 2"}


def test_without_derive_the_file_name_alone_is_not_a_participant(per_participant):
    schema = sps.propose_schema(per_participant["fixations"], "fixations")
    assert schema["participant"] is None


def test_a_split_numbers_its_columns_and_rules_read_earlier_ones(per_participant):
    rules = [
        {"split": "_"},
        {"column": "source_file_1", "pattern": r"User (?P<reader>\d+)"},
    ]
    schema = sps.propose_schema(per_participant["fixations"], "fixations", derive=rules)
    assert schema["participant"] is None  # neither name is a participant's
    fixations = sps.load_scanpath_data(
        fixations=per_participant["fixations"],
        fix_schema={**schema, "participant": "reader"},
        derive=rules,
    ).fixations
    assert sorted(fixations["reader"].unique()) == ["1", "2"]


def test_a_mapped_id_is_never_replaced(per_participant):
    """Like **Apply** on the import screen, a derived ID fills only an empty
    field; one the mapping names stays."""
    schema = sps.propose_schema(per_participant["fixations"], "fixations")
    schema["participant"] = "source_file"
    fixations = sps.load_scanpath_data(
        fixations=per_participant["fixations"],
        fix_schema=schema,
        derive=PARTICIPANT,
        names="canonical",
    ).fixations
    assert set(fixations["participant_id"]) == {"User 1_fixations", "User 2_fixations"}


def test_a_rule_for_one_table_is_left_to_the_loader_of_that_table(per_participant):
    """One list serves both loaders: the raw gaze rule is not the fixation
    loader's to apply, nor the fixations' rule the raw gaze loader's."""
    rules = [
        {"table": "fixations", "pattern": r"(?P<participant>.+)_fixations"},
        {"table": "raw_gaze", "pattern": r"(?P<participant>.+)_all_gaze"},
    ]
    fixations = sps.load_scanpath_data(
        fixations=per_participant["fixations"], derive=rules
    ).fixations
    gaze = sps.load_raw_gaze(per_participant["gaze"], derive=rules)
    assert set(fixations["participant"]) == {"User 1", "User 2"}
    assert set(gaze["participant"]) == {"User 1"}


@pytest.mark.parametrize(
    ("derive", "message"),
    [
        ("(participant)", "no named group"),
        ("(?P<p>", "not a regex"),
        ({"pattern": "(?P<p>.)", "split": "_"}, "not both"),
        ({"pattern": "(?P<p>.)", "tabel": "fixations"}, "Unknown derive rule key"),
        ({"pattern": "(?P<p>.)", "table": "gaze"}, "table is words, fixations"),
        ({"split": ""}, "split must be text"),
        ({"lower": True}, "needs a pattern"),
        (42, "takes a regex"),
    ],
)
def test_a_malformed_rule_says_what_is_wrong(derive, message):
    with pytest.raises(ValueError, match=message):
        parse_derive(derive)


def test_a_pattern_that_matches_no_file_name_says_so(per_participant):
    """A pattern for every table warns where it matches nothing, from the
    caller's own line: it may be meant for the other loader's table."""
    with pytest.warns(UserWarning, match="matches none of the fixations") as caught:
        sps.load_scanpath_data(
            fixations=per_participant["fixations"], derive=r"(?P<participant>P\d+)"
        )
    assert caught[0].filename == __file__
    with pytest.raises(ValueError, match="matches none of the fixations"):
        sps.load_scanpath_data(
            fixations=per_participant["fixations"],
            derive={"table": "fixations", "pattern": r"(?P<participant>P\d+)"},
        )


def test_one_pattern_serves_the_fixations_and_raw_gaze_loaders(per_participant):
    pattern = r"(?P<participant>.+)_fixations"
    fixations = sps.load_scanpath_data(
        fixations=per_participant["fixations"], derive=pattern
    ).fixations
    with pytest.warns(UserWarning, match="raw gaze table"):
        gaze = sps.load_raw_gaze(per_participant["gaze"], derive=pattern)
    assert set(fixations["participant"]) == {"User 1", "User 2"}
    assert "participant" not in gaze


def test_a_shared_words_file_never_takes_a_reader_from_its_name(
    per_participant, tmp_path
):
    """``ia_words`` matched as participant ``ia`` would leave every reading
    without its words; no fixation has it, so the Words table does not."""
    shared = tmp_path / "ia_words.csv"
    shared.write_text(per_participant["words"].read_text())
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        words, fixations = sps.load_scanpath_data(
            shared,
            per_participant["fixations"],
            derive=r"(?P<participant>[^_]+)_",
            names="canonical",
        )
    assert set(fixations["participant_id"]) == {"User 1", "User 2"}
    assert "participant" not in words


def test_a_rule_naming_the_words_table_reads_one_words_file_per_reader(tmp_path):
    rows = "trial,word_id,text,x,y,width,height\nt1,1,{},80,190,60,20\n"
    fixation_rows = "trial,x,y,duration\nt1,100,200,250\n"
    for reader, word in (("p1", "Hello"), ("p2", "Bye")):
        (tmp_path / f"{reader}_ia.csv").write_text(rows.format(word))
        (tmp_path / f"{reader}_fix.csv").write_text(fixation_rows)
    pattern = r"(?P<participant>p\d)_"
    words, _ = sps.load_scanpath_data(
        tmp_path / "*_ia.csv",
        tmp_path / "*_fix.csv",
        derive=[pattern, {"table": "words", "pattern": pattern}],
        names="canonical",
    )
    assert dict(zip(words["participant_id"], words["text"])) == {
        "p1": "Hello",
        "p2": "Bye",
    }


def test_recipe_derive_fills_the_recipes_empty_ids(per_participant):
    from scanpath_studio.analysis_recipe import load_recipe_sources

    schema = {"trial": "trial", "x": "x", "y": "y", "duration": "duration"}
    recipe = {"inputs": {"schemas": {"fixations": {**schema, "participant": None}}}}
    tables, _ = load_recipe_sources(
        recipe,
        per_participant["words"],
        per_participant["fixations"],
        derive={"table": "fixations", "pattern": r"(?P<participant>.+)_fixations"},
    )
    assert set(tables.fixations["participant"]) == {"User 1", "User 2"}


def test_a_recipe_line_on_a_column_its_table_lacks_says_which(per_participant):
    from scanpath_studio.analysis_recipe import load_recipe_sources

    line = {"table": "Fixations", "mode": SPLIT_MODE, "delimiter": "_"}
    frame = pd.read_csv(next(per_participant["fixations"].parent.glob("*.csv")))
    with pytest.raises(ValueError, match="needs 'source_file' in the fixations table"):
        load_recipe_sources(
            {"inputs": {"derive": [line]}}, per_participant["words"], frame
        )


def test_a_pattern_that_misses_some_file_names_warns(per_participant):
    with pytest.warns(UserWarning, match="does not match 1 of the fixations"):
        sps.load_scanpath_data(
            fixations=per_participant["fixations"],
            derive=r"(?P<participant>User 1)_",
        )


def test_a_group_named_like_a_column_warns_and_keeps_the_column(per_participant):
    with pytest.warns(UserWarning, match="already has trial"):
        frame = sps.load_scanpath_data(
            fixations=per_participant["fixations"],
            derive=r"(?P<trial>User \d)_",
        ).fixations
    assert frame["trial"].unique().tolist() == ["t1"]


def test_a_rule_that_reads_nothing_says_so(per_participant):
    """A frame has no file names; a rule reading them makes nothing."""
    frame = pd.DataFrame({"trial": ["t1"], "x": [1], "y": [2], "duration": [100]})
    with pytest.warns(UserWarning, match="no table here was read from files"):
        sps.load_scanpath_data(fixations=frame, derive=PARTICIPANT)
    with pytest.raises(ValueError, match="fixations table has no 'label' column"):
        sps.load_scanpath_data(
            fixations=per_participant["fixations"],
            derive={"table": "fixations", "column": "label", "split": "_"},
        )


def test_lines_the_import_screen_recorded_replay_as_it_applied_them():
    """A recorded line the screen passed over makes nothing here either: a
    regex line with no pattern yet, or one on a column the table lacks."""
    recorded = [
        {
            "table": "Fixations",
            "mode": REGEX_MODE,
            "column": "source_file",
            "pattern": "",
        },
        {
            "table": "Words table",
            "mode": SPLIT_MODE,
            "column": "gone",
            "delimiter": None,
        },
    ]
    rules = parse_derive(recorded)
    assert len(rules) == 1 and rules[0].recorded
    assert rules[0].line.delimiter == "_"
    frame = pd.DataFrame({"word": ["a"], "source_file": ["x_y"]})
    from scanpath_studio.derive_rules import derive_table

    assert derive_table(frame, TableKind.WORDS, rules).columns == []


# -- the CLI -----------------------------------------------------------------


def test_render_derive_reads_the_ids_from_the_file_names(per_participant, capsys):
    cli.main(
        [
            "render",
            "--fixations",
            str(per_participant["fixations"]),
            "--derive",
            r"(?P<participant>.+)_fixations",
            "--list-trials",
        ]
    )
    listed = capsys.readouterr().out
    assert "User 1" in listed and "User 2" in listed


def test_render_derive_split_and_json_rules_apply_in_order(per_participant, capsys):
    cli.main(
        [
            "render",
            "--fixations",
            str(per_participant["fixations"]),
            "--derive-split",
            "_",
            "--derive",
            json.dumps({"column": "source_file_1", "pattern": r"(?P<participant>.+)"}),
            "--list-trials",
        ]
    )
    listed = capsys.readouterr().out
    assert "User 1" in listed and "User 2" in listed


def test_derive_beside_a_bundled_dataset_is_refused():
    with pytest.raises(SystemExit, match="--derive"):
        cli.main(["render", "--sample", "--derive", "(?P<p>.+)", "--list-trials"])


def test_the_screen_titles_are_the_ones_recorded_lines_name():
    from scanpath_studio import wizard
    from scanpath_studio.source_tables import TABLE_TITLES

    for kind, title in TABLE_TITLES.items():
        assert wizard._TABLES[kind].title == title


def test_a_malformed_derive_flag_is_an_argument_error(capsys):
    with pytest.raises(SystemExit):
        cli.main(["render", "--sample", "--derive", "(participant)", "--list-trials"])
    assert "no named group" in capsys.readouterr().err


# -- a dataset added from a script, and Share → Code --------------------------


@pytest.fixture
def cache_dir(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "cache"
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    return root


def test_an_added_dataset_keeps_its_rules_for_edit_and_share(
    cache_dir, per_participant
):
    from scanpath_studio.source_tables import convert, kept_upload, read_kept

    sps.add_dataset(
        "Per participant",
        fixations=per_participant["fixations"],
        raw_gaze=per_participant["gaze"],
        derive=PARTICIPANT,
    )
    session: dict = {}
    assert persistence.restore_state(session, cache_dir)
    entry = session["_datasets"]["Per participant"]
    assert set(entry["fixations"]["participant_id"]) == {"User 1", "User 2"}
    recipe = entry["source_recipe"]
    assert recipe["derived"] == ["participant"]
    assert {line["table"] for line in recipe["derive"]} == {"Fixations", "Raw gaze"}
    # ✏️ Edit dataset reads the copy again and makes the columns again.
    kept = kept_upload(entry)
    assert kept is not None
    again = convert(read_kept(kept, entry["schemas"]), entry["schemas"])
    assert set(again.fixations["participant_id"]) == {"User 1", "User 2"}

    # Share → Code loads the files with the same rules, and says nothing is
    # left to recreate by hand.
    source = cs.upload_source("Per participant", recipe, words=False, fixations=True)
    assert "recreate" not in source.note
    assert source.options["derive"] == [
        {"table": "fixations", "pattern": PARTICIPANT},
        {"table": "raw_gaze", "pattern": PARTICIPANT},
    ]
    python = "\n".join(cs._upload_python(source))
    python = python.replace(
        repr(cs.UPLOAD_FIXATIONS_PLACEHOLDER), repr(str(per_participant["fixations"]))
    )
    namespace: dict = {"sps": sps}
    exec(compile(python, "<snippet>", "exec"), namespace)  # noqa: S102
    assert set(namespace["fixations"]["participant"]) == {"User 1", "User 2"}
    argv = cs._upload_cli(source)
    assert argv.count("--derive") == 2


def test_a_dataset_whose_rules_cannot_be_read_still_says_to_recreate_them():
    recipe = {"schemas": {}, "derived": ["session"]}
    source = cs.upload_source("Lab", recipe, words=True, fixations=False)
    assert "derive" not in source.options
    assert "`session`, made from the file names" in source.note


def test_a_recorded_line_round_trips_to_the_rule_a_script_writes():
    line = {
        "table": "Words table",
        "mode": REGEX_MODE,
        "column": "label",
        "delimiter": None,
        "pattern": r"(?P<text_id>\w+)",
        "lower": True,
    }
    rule = api_rule(line)
    assert rule == {
        "table": "words",
        "column": "label",
        "pattern": r"(?P<text_id>\w+)",
        "lower": True,
    }
    assert parse_derive(rule)[0].line == parse_derive(line)[0].line
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert api_rule({**line, "pattern": ""}) is None


def test_an_edited_dataset_keeps_the_lines_its_copy_derives_with():
    """✏️ Edit dataset writes the recipe again from the copy of the files
    (`source_tables.source_recipe`), so the lines stay for Share → Code."""
    from scanpath_studio.source_tables import (
        DeriveLine,
        KeptTable,
        KeptUpload,
        SourceTable,
        SourceTables,
        source_recipe,
    )

    line = DeriveLine(REGEX_MODE, pattern=PARTICIPANT)
    kept = KeptUpload(
        {
            TableKind.FIXATIONS: KeptTable(
                token="t",
                columns=("x",),
                multi=True,
                read_kind="fixations",
                derive=(line,),
            )
        }
    )
    frame = pd.DataFrame({"participant": ["User 1"], "x": [1]})
    sources = SourceTables(
        {TableKind.FIXATIONS: SourceTable(frame, derived=frozenset({"participant"}))}
    )
    recipe = source_recipe(sources, {"fixations": {"participant": "participant"}}, kept)
    assert recipe["derived"] == ["participant"]
    assert cs.replayed_derive(recipe) == [
        {"table": "fixations", "pattern": PARTICIPANT}
    ]
