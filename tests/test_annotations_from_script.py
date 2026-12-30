"""A saved dataset's annotations read and written from a script
(`api.read_annotations` / `write_annotations`, `scanpath-studio annotations`).

They live where the app keeps them — the recovery cache's manifest — so a
reviewer sees a script's tags in the app, and a script reads back what the
reviewers marked.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

import scanpath_studio.api as sps
import scanpath_studio.dataio.annotations as ann
from scanpath_studio import cli
from scanpath_studio.dataio import persistence
from scanpath_studio.dataio.data import read_sample_tables
from scanpath_studio.shared.constants import (
    AUTHOR_CHOICE,
    DATASET_ALIASES_KEY,
    DEMO_CHOICE,
    SAMPLE_DATA_NAME,
)
from tests.conftest import APP_SCRIPT, editor_key

#: One of the bundled demo's readings, as its trial picker keys it.
DEMO_READING = ("l37_273", "l37_273_2_1_1_Ele")


@pytest.fixture
def cache_dir(tmp_path, monkeypatch) -> Path:
    """A private cache folder, with saving on: never the user's own."""
    root = tmp_path / "cache"
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    return root


@pytest.fixture(scope="module")
def sample():
    """The demo's paragraph screens, as a dataset of one screen per reading.

    Multi-screen datasets have their own tests below."""
    return tuple(
        frame[frame["part"].eq("Paragraph")].drop(
            columns=["part", "screen_index", "combined_screen"]
        )
        for frame in read_sample_tables()
    )


@pytest.fixture
def pilot(cache_dir, sample) -> list[tuple[str, str]]:
    """A saved dataset, *Pilot*; its readings as the trial picker lists them."""
    sps.add_dataset("Pilot", *sample)
    trials = sps.list_trials(*sps.load_scanpath_data(*sample))
    return sorted(zip(trials["participant_id"], trials["unique_trial_id"]))


def _manifest(root: Path) -> dict:
    return json.loads((root / "manifest.json").read_text(encoding="utf-8"))


def _rows(frame: pd.DataFrame) -> list[dict]:
    """The table's rows, a blank cell as ``None``."""
    return frame.astype(object).where(frame.notna(), None).to_dict("records")


def test_a_dataset_without_annotations_reads_as_an_empty_table(pilot):
    frame = sps.read_annotations("pilot")
    assert frame.empty
    assert list(frame.columns) == [
        "participant_id",
        "trial_id",
        "star",
        "tags",
        "note",
    ]


def test_merging_joins_tags_and_a_given_star_or_note_wins(pilot):
    (p, t), (p2, t2) = pilot[0], pilot[1]
    sps.write_annotations(
        "Pilot",
        [
            {"participant_id": p, "trial_id": t, "star": True, "tags": ["Review"]},
            {"participant_id": p2, "trial_id": t2, "note": "Keep"},
        ],
    )
    result = sps.write_annotations(
        "Pilot",
        pd.DataFrame(
            {
                "participant_id": [p, p, p2],
                "trial_id": [t, t, t2],
                # Two rows on one reading add their tags together.
                "tags": ["Few fixations", ["Long"], None],
                "note": [None, "Short", None],
                # A blank star leaves the reading's own.
                "star": [None, None, False],
            }
        ),
    )
    assert (result.dataset, result.written, result.annotated) == ("Pilot", 2, 2)
    assert result.unknown.empty
    assert _rows(sps.read_annotations("Pilot")) == [
        {
            "participant_id": p,
            "trial_id": t,
            "star": True,
            "tags": ["Few fixations", "Long", "Review"],
            "note": "Short",
        },
        {
            "participant_id": p2,
            "trial_id": t2,
            "star": False,
            "tags": [],
            "note": "Keep",
        },
    ]


def test_the_table_read_back_can_be_written_as_records(pilot):
    p, t = pilot[0]
    given = [{"participant_id": p, "trial_id": t, "star": True, "tags": ["A"]}]
    sps.write_annotations("Pilot", given)
    first = sps.read_annotations("Pilot")
    assert first["star"].tolist() == [True]
    sps.write_annotations("Pilot", first.to_dict("records"), mode="replace")
    pd.testing.assert_frame_equal(sps.read_annotations("Pilot"), first)


def test_replace_makes_the_annotations_exactly_the_ones_given(pilot):
    (p, t), (p2, t2) = pilot[0], pilot[1]
    sps.write_annotations("Pilot", [{"participant_id": p, "trial_id": t, "star": True}])
    result = sps.write_annotations(
        "Pilot",
        pd.DataFrame({"participant_id": [p2], "trial_id": [t2], "tags": ["A; B"]}),
        mode="replace",
    )
    assert result.annotated == 1
    assert _rows(sps.read_annotations("Pilot")) == [
        {
            "participant_id": p2,
            "trial_id": t2,
            "star": False,
            "tags": ["A", "B"],
            "note": "",
        }
    ]
    # Replaced by an entry with nothing on it: none left, and none stored.
    sps.write_annotations(
        "Pilot", [{"participant_id": p2, "trial_id": t2, "star": False}], mode="replace"
    )
    assert sps.read_annotations("Pilot").empty
    assert (
        "Pilot"
        not in _manifest(Path(persistence.state_directory()))["annotations"]["datasets"]
    )


@pytest.mark.parametrize(
    "given",
    [[], [{"participant_id": "ghost", "trial_id": "t9", "tags": ["A"]}]],
    ids=["nothing", "another-datasets-readings"],
)
def test_a_replace_that_names_none_of_the_readings_deletes_nothing(pilot, given):
    """An empty file, or one made for another dataset, would otherwise leave
    the dataset with no annotations at all."""
    p, t = pilot[0]
    sps.write_annotations(
        "Pilot", [{"participant_id": p, "trial_id": t, "note": "Keep"}]
    )
    with pytest.raises(ValueError, match="not replaced"):
        sps.write_annotations("Pilot", given, mode="replace")
    assert _rows(sps.read_annotations("Pilot"))[0]["note"] == "Keep"


def test_two_file_records_on_one_reading_must_agree(pilot):
    """As the app's Import requires of an annotations file."""
    p, t = pilot[0]
    with pytest.raises(ValueError, match="disagree"):
        sps.write_annotations(
            "Pilot",
            [
                {"participant_id": p, "trial_id": t, "tags": ["A"]},
                {"participant_id": p, "trial_id": t, "tags": ["B"]},
            ],
        )


def test_text_ids_are_kept_as_written_and_numbers_as_ids(cache_dir):
    """A text id ending in `.0` is a different id from the one without it, as
    in the app; a number read as a decimal (`3.0`) is the trial `3`."""
    fixations = pd.DataFrame(
        {"participant_id": ["1", "p"], "trial_id": ["3", "t.0"], "x": [1.0, 2.0]}
    )
    persistence.store_dataset(
        {"words": pd.DataFrame(), "fixations": fixations}, "Ids", root=cache_dir
    )
    result = sps.write_annotations(
        "Ids",
        pd.DataFrame(
            {"participant_id": [1.0, "p"], "trial_id": [3.0, "t.0"], "tags": "A"}
        ).astype({"trial_id": object}),
    )
    assert result.unknown.empty, result.unknown
    numbers = pd.DataFrame({"participant_id": [1.0], "trial_id": [3.0], "tags": "B"})
    assert sps.write_annotations("Ids", numbers).unknown.empty


def test_readings_the_dataset_lacks_are_reported_and_left_out(pilot):
    p, t = pilot[0]
    result = sps.write_annotations(
        "Pilot",
        pd.DataFrame(
            {
                "participant_id": [p, "ghost", p],
                "trial_id": [t, "t9", t],
                "screen_id": [None, None, "page 2"],
                "tags": ["Review"] * 3,
            }
        ),
    )
    assert result.written == 1
    assert _rows(result.unknown) == [
        {"participant_id": "ghost", "trial_id": "t9", "screen_id": None},
        {"participant_id": p, "trial_id": t, "screen_id": "page 2"},
    ]
    assert len(sps.read_annotations("Pilot")) == 1


def test_a_frame_under_the_datasets_own_names_is_read(pilot, sample):
    """`load_scanpath_data` names columns as the dataset does — the sample's
    trial id is `unique_trial_id` — and a table built from it still names
    the readings the app lists."""
    _, fixations = sps.load_scanpath_data(*sample)
    first = fixations.groupby(["participant_id", "unique_trial_id"]).size()
    flagged = first.head(2).reset_index()[["participant_id", "unique_trial_id"]]
    flagged["tags"] = "Few fixations"
    result = sps.write_annotations("Pilot", flagged)
    assert result.written == 2 and result.unknown.empty


@pytest.mark.parametrize(
    ("table", "message"),
    [
        (pd.DataFrame({"trial_id": ["t"], "tags": ["x"]}), "participant_id"),
        (pd.DataFrame({"participant_id": ["p"], "trial_id": ["t"]}), "annotates"),
        (
            pd.DataFrame({"participant_id": ["p"], "trial_id": ["t"], "star": [3]}),
            "true or false",
        ),
        (
            pd.DataFrame(
                {
                    "participant_id": ["p", "p"],
                    "trial_id": ["t", "t"],
                    "note": ["a", "b"],
                }
            ),
            "another note",
        ),
        ({"schema": 3}, "no annotations list"),
        ([{"participant_id": "p", "trial_id": "t", "star": "yes"}], "true or false"),
    ],
)
def test_annotations_in_no_usable_form_save_nothing(pilot, table, message):
    root = Path(persistence.state_directory())
    before = (root / "manifest.json").read_bytes()
    with pytest.raises(ValueError, match=message):
        sps.write_annotations("Pilot", table)
    assert (root / "manifest.json").read_bytes() == before


def test_the_wrong_kind_of_value_is_a_type_error(pilot):
    with pytest.raises(TypeError):
        sps.write_annotations("Pilot", 3)


def test_an_unknown_mode_is_refused(pilot):
    with pytest.raises(ValueError, match="merge"):
        sps.write_annotations("Pilot", [], mode="append")


def test_a_name_no_dataset_has_is_not_found(pilot):
    with pytest.raises(sps.StoredDatasetNotFoundError, match="Nope"):
        sps.read_annotations("Nope")
    with pytest.raises(sps.StoredDatasetNotFoundError, match="Nope"):
        sps.write_annotations("Nope", [{"participant_id": "p", "trial_id": "t"}])
    # The upload and authoring slots are data sources, not datasets.
    with pytest.raises(sps.StoredDatasetNotFoundError):
        sps.read_annotations("Upload tables")


@pytest.mark.parametrize(
    ("given", "starred"),
    [
        ({"star": True}, True),
        ({"favorite": None, "star": True}, True),
        ({"favorite": False, "star": True}, False),
    ],
)
def test_a_records_older_favorite_wins_unless_it_is_blank(given, starred):
    record = {"participant_id": "p", "trial_id": "t", **given}
    assert ann.record_entries([record])["p", "t"]["star"] is starred


def test_a_table_joined_from_old_and_new_exports_keeps_every_star():
    ids = {"participant_id": ["p"], "trial_id": ["t1"]}
    joined = pd.concat(
        [
            pd.DataFrame({**ids, "favorite": [True]}),
            pd.DataFrame({**ids, "trial_id": ["t2"], "star": [True]}),
            pd.DataFrame({**ids, "trial_id": ["t3"], "favorite": [""], "star": [True]}),
        ]
    )
    entries = ann.frame_entries(joined)
    assert [entries["p", t]["star"] for t in ("t1", "t2", "t3")] == [True] * 3


class TestBuiltinDatasets:
    """The built-in and public datasets' annotations, filed in the cache under
    the key the app's dataset list uses."""

    def test_the_demo_reads_empty_before_anything_is_saved(self, cache_dir):
        frame = sps.read_annotations("bundled DEMO")
        assert frame.empty
        assert list(frame.columns) == list(ann.FRAME_COLUMNS)
        assert not (cache_dir / "manifest.json").exists()

    def test_the_demo_is_written_checked_against_its_readings(self, cache_dir):
        p, t = DEMO_READING
        result = sps.write_annotations(
            "Bundled demo",
            pd.DataFrame(
                {
                    "participant_id": [p, p, p, "ghost"],
                    "trial_id": [t, t, t, "t9"],
                    "screen_id": ["Title", "Nope", None, None],
                    "tags": ["Title", "Page", "Trial", "Ghost"],
                }
            ),
        )
        assert (result.dataset, result.written, result.annotated) == (
            SAMPLE_DATA_NAME,
            2,
            2,
        )
        assert _rows(result.unknown) == [
            {"participant_id": "ghost", "trial_id": "t9", "screen_id": None},
            {"participant_id": p, "trial_id": t, "screen_id": "Nope"},
        ]
        owners = _manifest(cache_dir)["annotations"]["datasets"]
        assert set(owners) == {DEMO_CHOICE}
        frame = sps.read_annotations("sample DATA")
        assert _rows(frame[["screen_id", "tags"]]) == [
            {"screen_id": None, "tags": ["Trial"]},
            {"screen_id": "Title", "tags": ["Title"]},
        ]
        # The blank screen of a record is blank, however pandas writes it.
        records = frame.to_dict("records")
        assert sps.write_annotations(
            "Sample data", records, mode="replace"
        ).unknown.empty
        pd.testing.assert_frame_equal(sps.read_annotations("Sample data"), frame)

    def test_a_public_corpus_is_written_without_loading_it(self, cache_dir):
        # The list shows a public corpus by its short name.
        result = sps.write_annotations(
            "potec",
            [{"participant_id": "0", "trial_id": "b0", "tags": ["QC"]}],
        )
        assert (result.written, len(result.unknown)) == (1, 0)
        assert result.dataset == "PoTeC"
        frame = sps.read_annotations("PoTeC — Potsdam Textbook Corpus")
        assert "screen_id" not in frame
        assert frame["tags"].tolist() == [["QC"]]
        # The OneStop regimes keep screens, so their table always lists them.
        assert "screen_id" in sps.read_annotations("OneStop · Ordinary reading")
        assert "screen_id" in sps.read_annotations("OneStop — Ordinary reading")

    def test_a_hand_drawn_sample_is_found_by_its_shown_name(self, cache_dir):
        sps.write_annotations(
            "Hand-drawn sample (Hebrew)",
            [{"participant_id": "p", "trial_id": "t", "star": True}],
        )
        owners = _manifest(cache_dir)["annotations"]["datasets"]
        assert set(owners) == {"builtin:manual_sample_he"}
        assert sps.read_annotations("builtin:manual_sample_he")["star"].tolist() == [
            True
        ]

    def test_a_saved_datasets_annotations_are_left_as_they_were(self, pilot):
        p, t = pilot[0]
        sps.write_annotations(
            "Pilot", [{"participant_id": p, "trial_id": t, "note": "A"}]
        )
        sps.write_annotations(
            DEMO_CHOICE, [{"participant_id": p, "trial_id": t, "note": "B"}]
        )
        assert sps.read_annotations("Pilot")["note"].tolist() == ["A"]
        assert sps.read_annotations(DEMO_CHOICE)["note"].tolist() == ["B"]

    def test_the_cli_exports_and_imports_the_demos(self, cache_dir, tmp_path, capsys):
        p, t = DEMO_READING
        table = tmp_path / "flags.csv"
        table.write_text(
            f"participant_id,trial_id,tags\n{p},{t},QC\n", encoding="utf-8"
        )
        cli.main(["annotations", "import", "Bundled demo", str(table)])
        assert "Saved annotations on 1 reading of 'Sample data'" in (
            capsys.readouterr().out
        )
        out = tmp_path / "out.json"
        cli.main(["annotations", "export", "sample data", "-o", str(out)])
        assert json.loads(out.read_text(encoding="utf-8"))["dataset"] == (
            SAMPLE_DATA_NAME
        )

    def test_the_app_filters_the_demo_by_a_tag_a_script_wrote(self, cache_dir):
        """End to end: the app opens on the demo, offers a script's tag as a
        trial filter, and filtering by it leaves exactly the tagged reading."""
        from streamlit.testing.v1 import AppTest

        from tests.conftest import picker_trial_id

        p, t = DEMO_READING
        sps.write_annotations(
            DEMO_CHOICE, [{"participant_id": p, "trial_id": t, "tags": ["From QC"]}]
        )
        at = AppTest.from_file(APP_SCRIPT)
        at.run(timeout=180)
        assert not at.exception, [e.value for e in at.exception]
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        tags = at.multiselect(key=editor_key(at, "filter_req_tags"))
        assert "From QC" in tags.options
        tags.set_value(["From QC"]).run(timeout=180)
        assert not at.exception, [e.value for e in at.exception]
        picker = at.selectbox(key=editor_key(at, "single_trial_id"))
        assert [picker_trial_id(o).split()[0] for o in picker.options] == [t]

    def test_a_renamed_built_in_is_found_by_its_new_name(self, cache_dir):
        p, t = DEMO_READING
        sps.write_annotations(DEMO_CHOICE, [{"participant_id": p, "trial_id": t}])
        manifest = _manifest(cache_dir)
        manifest["session"][DATASET_ALIASES_KEY] = {DEMO_CHOICE: "Class demo"}
        (cache_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        result = sps.write_annotations(
            "class demo", [{"participant_id": p, "trial_id": t, "tags": ["A"]}]
        )
        assert (result.dataset, result.written) == ("Class demo", 1)
        assert sps.read_annotations("Bundled demo")["tags"].tolist() == [["A"]]


def test_every_built_in_dataset_is_found_by_the_name_the_list_shows():
    """The built-ins a script can annotate are every dataset the app lists
    that is not an upload, each under the name its picker renders."""
    from scanpath_studio.ui import dataset_registry

    listed = {
        *dataset_registry.public_dataset_registry(),
        *dataset_registry._BUILTIN_DATASET_ABOUT,
    }
    listed -= {AUTHOR_CHOICE}
    assert set(persistence.BUILTIN_ANNOTATION_DATASETS) == listed
    for token, shown in persistence.BUILTIN_ANNOTATION_DATASETS.items():
        assert shown == dataset_registry.picker_name_for(token), token


def test_saving_turned_off_is_an_error(pilot, monkeypatch):
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "0")
    with pytest.raises(RuntimeError, match="turned off"):
        sps.write_annotations("Pilot", [])


def test_the_app_files_written_by_a_path_import(pilot, tmp_path):
    """The app's exported `annotations.json` and a CSV both import by path."""
    (p, t), (p2, t2) = pilot[0], pilot[1]
    exported = tmp_path / "annotations.json"
    exported.write_text(
        ann.serialize({(p, t): {"star": True, "tags": ["Review"], "note": "n"}}),
        encoding="utf-8",
    )
    sps.write_annotations("Pilot", exported)
    table = tmp_path / "flags.csv"
    # `favorite` is the older name of the `star` column.
    table.write_text(
        f"participant_id,trial_id,favorite,tags,note\n{p2},{t2},yes,A;B,\n",
        encoding="utf-8",
    )
    sps.write_annotations("Pilot", str(table))
    assert _rows(sps.read_annotations("Pilot")) == [
        {
            "participant_id": p,
            "trial_id": t,
            "star": True,
            "tags": ["Review"],
            "note": "n",
        },
        {
            "participant_id": p2,
            "trial_id": t2,
            "star": True,
            "tags": ["A", "B"],
            "note": "",
        },
    ]


def test_the_other_saved_annotations_are_left_as_they_were(pilot, sample):
    (p, t) = pilot[0]
    sps.add_dataset("Other", *sample, select=False)
    sps.write_annotations("Other", [{"participant_id": p, "trial_id": t, "note": "B"}])
    sps.write_annotations("Pilot", [{"participant_id": p, "trial_id": t, "note": "A"}])
    sps.write_annotations(
        "Pilot", [{"participant_id": p, "trial_id": t, "star": False}], mode="replace"
    )
    assert sps.read_annotations("Pilot").empty
    assert _rows(sps.read_annotations("Other"))[0]["note"] == "B"


def test_screens_are_checked_on_a_multipart_dataset(cache_dir):
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1"],
            "trial_id": ["t1", "t1", "t2"],
            "screen_id": ["s1", "s2", "s1"],
            "x": [1.0, 2.0, 3.0],
            "y": [1.0, 2.0, 3.0],
        }
    )
    persistence.store_dataset(
        {"words": pd.DataFrame(), "fixations": fixations}, "Pages", root=cache_dir
    )
    result = sps.write_annotations(
        "Pages",
        pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1"],
                "trial_id": ["t1", "t2", "t1"],
                "screen_id": ["s2", "s2", None],
                "tags": ["Page", "Page", "Trial"],
            }
        ),
    )
    assert result.written == 2
    assert _rows(result.unknown) == [
        {"participant_id": "p1", "trial_id": "t2", "screen_id": "s2"}
    ]
    frame = sps.read_annotations("Pages")
    assert list(frame.columns) == list(ann.FRAME_COLUMNS)
    assert _rows(frame[["trial_id", "screen_id"]]) == [
        {"trial_id": "t1", "screen_id": None},
        {"trial_id": "t1", "screen_id": "s2"},
    ]


def test_an_open_tabs_own_edits_are_kept_beside_a_scripts(pilot):
    """A tab that restored the saved work, then edited another reading while a
    script wrote, saves both: annotations merge by reading."""
    root = Path(persistence.state_directory())
    (p, t), (p2, t2) = pilot[0], pilot[1]
    session: dict = {}
    assert persistence.restore_state(session, root)
    persistence.save_state(session, root)
    sps.write_annotations(
        "Pilot", [{"participant_id": p, "trial_id": t, "tags": ["QC"]}]
    )
    ann.activate_dataset(session, "Pilot", adopt=False)
    session[ann.ANNOTATIONS_STATE_KEY] = {
        **session[ann.ANNOTATIONS_STATE_KEY],
        (p2, t2): {"star": True, "tags": [], "note": ""},
    }
    assert persistence.save_state(session, root)
    store = ann.records_to_store(_manifest(root)["annotations"]["datasets"]["Pilot"])
    assert store == {
        (p, t): {"star": False, "tags": ["QC"], "note": ""},
        (p2, t2): {"star": True, "tags": [], "note": ""},
    }


class TestCli:
    def test_export_and_import(self, pilot, tmp_path, capsys):
        p, t = pilot[0]
        table = tmp_path / "flags.csv"
        table.write_text(
            f"participant_id,trial_id,tags,note\n{p},{t},Review; Long,Check\n"
            "ghost,t9,Review,\n",
            encoding="utf-8",
        )
        cli.main(["annotations", "import", "pilot", str(table)])
        out = capsys.readouterr().out
        assert "Saved annotations on 1 reading of 'Pilot'" in out
        assert "1 reading is not in the dataset and was left out" in out
        assert "ghost / t9" in out

        as_json, as_csv = tmp_path / "out.json", tmp_path / "out.csv"
        cli.main(["annotations", "export", "Pilot", "-o", str(as_json)])
        cli.main(["annotations", "export", "Pilot", "-o", str(as_csv)])
        assert "Wrote 1 annotated reading of 'Pilot'" in capsys.readouterr().out
        document = json.loads(as_json.read_text(encoding="utf-8"))
        assert document["dataset"] == "Pilot"
        assert ann.deserialize(as_json.read_text(encoding="utf-8")) == {
            (p, t): {"star": False, "tags": ["Long", "Review"], "note": "Check"}
        }
        assert pd.read_csv(as_csv).to_dict("records") == [
            {
                "participant_id": p,
                "trial_id": t,
                "star": False,
                "tags": "Long; Review",
                "note": "Check",
            }
        ]
        # What `export` writes imports back as it was, in either format.
        cli.main(["annotations", "import", "Pilot", str(as_csv), "--replace"])
        cli.main(["annotations", "import", "Pilot", str(as_json), "--replace"])
        assert (
            ann.deserialize(as_json.read_text(encoding="utf-8"))
            == (persistence.stored_annotations("Pilot")[1])
        )

    def test_newer_file_warns_and_imports_known_fields(self, pilot, tmp_path):
        path = tmp_path / "newer.json"
        participant, trial = pilot[0]
        record = {"participant_id": participant, "trial_id": trial, "note": "Check"}
        path.write_text(
            json.dumps({"schema": ann.SCHEMA_VERSION + 1, "annotations": [record]})
        )
        with pytest.warns(UserWarning, match="newer format") as caught:
            cli.main(["annotations", "import", "Pilot", str(path)])
        assert len(caught) == 1
        assert (
            persistence.stored_annotations("Pilot")[1][(participant, trial)]["note"]
            == "Check"
        )

    def test_errors_exit_with_the_reason(self, pilot, tmp_path):
        with pytest.raises(SystemExit, match="No dataset named 'Nope'"):
            cli.main(["annotations", "export", "Nope", "-o", str(tmp_path / "a.csv")])
        with pytest.raises(SystemExit, match=r"\.json or \.csv"):
            cli.main(["annotations", "export", "Pilot", "-o", str(tmp_path / "a.txt")])
        bad = tmp_path / "bad.json"
        bad.write_text('{"schema": 3}', encoding="utf-8")
        with pytest.raises(SystemExit, match="Nothing imported"):
            cli.main(["annotations", "import", "Pilot", str(bad)])


@pytest.mark.timeout(300)
def test_the_app_filters_by_a_tag_a_script_wrote(pilot):
    """End to end: a script tags two readings of the saved dataset; a fresh
    app session offers the tag as a trial filter, and filtering by it leaves
    exactly those readings."""
    from streamlit.testing.v1 import AppTest

    from tests.conftest import picker_trial_id

    participant = pilot[0][0]
    tagged = [t for p, t in pilot if p == participant][:2]
    sps.write_annotations(
        "Pilot",
        pd.DataFrame(
            {
                "participant_id": [participant] * 2,
                "trial_id": tagged,
                "tags": ["Flagged by QC"] * 2,
            }
        ),
    )

    at = AppTest.from_file(APP_SCRIPT)
    at.run(timeout=180)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["data_source_choice"] == "Pilot"
    tags = at.multiselect(key=editor_key(at, "filter_req_tags"))
    assert "Flagged by QC" in tags.options
    tags.set_value(["Flagged by QC"]).run(timeout=180)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["_trial_filters"].annotations == {
        "required_tags": ["Flagged by QC"]
    }
    picker = at.selectbox(key=editor_key(at, "single_trial_id"))
    # The picker marks a tagged trial with 🏷️ after its id.
    shown = sorted(picker_trial_id(o).split()[0] for o in picker.options)
    assert shown == sorted(tagged)


def test_a_concatenated_table_with_repeated_labels_is_read(pilot):
    """`pd.concat` repeats index labels; rows are still read one by one, and
    a missing value inside a list of tags is no tag."""
    (p, t), (p2, t2) = pilot[0], pilot[1]
    first = pd.DataFrame(
        {"participant_id": [p], "trial_id": [t], "tags": [["A", None]]}
    )
    second = pd.DataFrame({"participant_id": [p2], "trial_id": [t2], "tags": ["B"]})
    result = sps.write_annotations("Pilot", pd.concat([first, second]))
    assert result.written == 2
    assert sps.read_annotations("Pilot")["tags"].tolist() == [["A"], ["B"]]


def test_a_record_without_a_star_agrees_with_one_whose_star_is_false(pilot):
    """As the app's file reader reads them, both are not starred."""
    p, t = pilot[0]
    sps.write_annotations(
        "Pilot",
        [
            {"participant_id": p, "trial_id": t, "tags": ["A"]},
            {"participant_id": p, "trial_id": t, "tags": ["A"], "star": False},
        ],
    )
    assert _rows(sps.read_annotations("Pilot"))[0]["tags"] == ["A"]


def test_the_cli_lists_a_missing_whole_trial_without_a_screen(pilot, tmp_path, capsys):
    p, t = pilot[0]
    table = tmp_path / "flags.csv"
    table.write_text(
        f"participant_id,trial_id,screen_id,tags\nghost,t9,,A\n{p},{t},page 9,A\n",
        encoding="utf-8",
    )
    cli.main(["annotations", "import", "Pilot", str(table)])
    out = capsys.readouterr().out
    assert "  ghost / t9\n" in out and f"{p} / {t} / screen page 9" in out
    assert "nan" not in out
