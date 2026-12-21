"""The EyeGenBench local-corpora script on small copies of each download."""

from __future__ import annotations

import importlib.util
import io
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.setup_file import read_setup_file

_SCRIPT = Path(__file__).parents[1] / "scripts" / "eyegenbench_local_corpora.py"


@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("eyegenbench_local", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    # Its dataclasses resolve the module by name while the module runs.
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module


def _zip(path: Path, members: dict[str, str]) -> None:
    with zipfile.ZipFile(path, "w") as zipped:
        for name, text in members.items():
            zipped.writestr(name, text)


def _csv(frame: pd.DataFrame, **kw) -> str:
    out = io.StringIO()
    frame.to_csv(out, index=False, **kw)
    return out.getvalue()


#: Two words on one line, 100 px wide each, and three fixations: one on each
#: word and one off the text.
_BOXES = [(100, 200, 50, 90), (200, 300, 50, 90)]
_FIXES = [(150.0, 70.0, 1), (250.0, 70.0, 2), (900.0, 600.0, None)]


def _provo(downloads: Path) -> None:
    pd.DataFrame(
        {
            "RECORDING_SESSION_LABEL": ["80"] * 3,
            "TRIAL_INDEX": [12] * 3,
            "trial": [1] * 3,
            "CURRENT_FIX_INDEX": [1, 2, 3],
            "CURRENT_FIX_START": [0, 250, 500],
            "CURRENT_FIX_END": [200, 450, 700],
            "CURRENT_FIX_DURATION": [200, 200, 200],
            "CURRENT_FIX_X": [f[0] for f in _FIXES],
            "CURRENT_FIX_Y": [f[1] for f in _FIXES],
            "CURRENT_FIX_PUPIL": [900] * 3,
            "CURRENT_FIX_BLINK_AROUND": ["NONE"] * 3,
            "CURRENT_FIX_INTEREST_AREA_INDEX": ["1", "2", "."],
            "CURRENT_FIX_INTEREST_AREA_LABEL": ["Ñame", "two", "."],
            "UNUSED": [0] * 3,
        }
    ).to_csv(
        downloads / "Provo_Corpus-Additional_Eyetracking_Data-Fixation_Report.csv",
        index=False,
        encoding="latin-1",
    )
    rows = []
    for reader in ("Sub01", "Sub02"):  # one row per reader and word
        for ia, (left, right, top, bottom) in enumerate(_BOXES, start=1):
            rows.append(
                dict(
                    Participant_ID=reader,
                    Text_ID=1,
                    IA_ID=ia,
                    IA_LABEL=["Ñame ", "two. "][ia - 1],
                    Word=[None, "two"][ia - 1],
                    Word_Number=ia,
                    Sentence_Number=1,
                    Word_In_Sentence_Number=ia,
                    Word_Length=4,
                    Word_POS="Noun",
                    Word_Content_Or_Function="Content",
                    OrthoMatchModel=0.1,
                    IA_LEFT=left,
                    IA_RIGHT=right,
                    IA_TOP=top,
                    IA_BOTTOM=bottom,
                )
            )
    pd.DataFrame(rows).to_csv(
        downloads / "Provo_Corpus-Eyetracking_Data.csv", index=False, encoding="latin-1"
    )


def _emtec(downloads: Path) -> None:
    pd.DataFrame(
        {
            "subject_id": ["ET_01"] * 2,
            "item_id": ["item01"] * 2,
            "model": ["phi2"] * 2,
            "decoding_strategy": ["greedy_search"] * 2,
            "TRIAL_ID": [3, 3],
            "fixation_index": [1, 2],
            "fixation_duration": [180.5, 220.0],
            "fix_mean_x": [150.0, 250.0],
            "fix_mean_y": [70.0, 70.0],
            "word_id": [0, 1],
            "word": ["Once", "upon"],
        }
    ).to_csv(downloads / "fixations_corrected.csv", sep="\t", index=False)
    # The word boxes as an unpacked folder (the other corpora read zips).
    aois = downloads / "unique_aois"
    aois.mkdir()
    pd.DataFrame(
        {
            "word_index": [0, 1],
            "y_top": [50, 50],
            "y_bottom": [90, 90],
            "x_left": [100, 200],
            "x_right": [200, 300],
            "word": ["Once", "upon"],
        }
    ).to_csv(aois / "phi2_greedy_search_item01_coordinates.csv", sep="\t", index=False)


def _colagaze(downloads: Path) -> None:
    justfix = (
        "CURRENT_FIX_INDEX\tRECORDING_SESSION_LABEL\tCURRENT_FIX_INDEX\t"
        "CURRENT_FIX_X\tCURRENT_FIX_Y\titemid\tCURRENT_FIX_DURATION\tonset\t"
        "offset\tCURRENT_FIX_INTEREST_AREA_INDEX\n"
        "1\t7\t1\t150.0\t70.0\t3\t200\t1000\t1200\t1\n"
        "2\t7\t2\t250.0\t70.0\t3\t200\t1250\t1450\t2\n"
        "3\t7\t3\t900.0\t600.0\t3\t200\t1500\t1700\t-1000\n"
    )
    _zip(downloads / "fixations.zip", {"reader7_3.justfix": justfix})
    header = "item_id,word_number,word,x_coordinates_range,y_coordinates_range,\n"
    (downloads / "coordinates1.csv").write_text(
        header + '3,1,One,"(100, 200)","(50, 90)",\n3,2,two,"(200, 300)","(50, 90)",\n'
    )
    (downloads / "coordinates2.csv").write_text(
        header + '4,1,Other,"(100, 200)","(50, 90)",\n'
    )


def _ggtg(downloads: Path) -> None:
    fixations = pd.DataFrame(
        {
            "stimulus": ["fish-pos.text.0", "fish-pos.text.1", "fish-pos.text.1"],
            "onset": [0, 5000, 5300],
            "offset": [200, 5200, 5500],
            "duration": [200, 200, 200],
            "location_x": [150.0, 250.0, 900.0],
            "location_y": [70.0, 70.0, 600.0],
            "aoi_index": [0, 1, None],
            "aoi_content": ["Last", "week", None],
        }
    )
    _zip(downloads / "fixations.zip", {"cleaned-nogaps/P01.csv": _csv(fixations)})

    def page(index: int, word: str, box: tuple[int, int, int, int]) -> str:
        left, right, top, bottom = box
        return _csv(
            pd.DataFrame(
                dict(
                    index=[index],
                    left=[left],
                    top=[top],
                    right=[right],
                    bottom=[bottom],
                    section=[None],
                    line=[0],
                    content=[word],
                )
            )
        )

    _zip(
        downloads / "aois.zip",
        {
            "fish-pos.text.0.word.csv": page(0, "Last", _BOXES[0]),
            "fish-pos.text.1.word.csv": page(1, "week", _BOXES[1]),
            # Not a text page: left out.
            "fish-pos.question.word.csv": page(0, "Why", _BOXES[0]),
        },
    )


_BUILDERS = {"Provo": _provo, "EMTeC": _emtec, "CoLAGaze": _colagaze, "GGTG": _ggtg}


@pytest.fixture
def root(tmp_path):
    root = tmp_path / "EyeGenBench"
    for corpus, build in _BUILDERS.items():
        downloads = root / "code" / "data" / corpus / "downloads"
        downloads.mkdir(parents=True)
        build(downloads)
    return root


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("SCANPATH_STUDIO_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")


def _load(folder: Path):
    return api.load_scanpath_data(
        folder / "words.csv",
        folder / "fixations.csv",
        setup_file=folder / "setup.json",
        names="canonical",
    )


@pytest.mark.parametrize("corpus", list(_BUILDERS))
def test_each_folder_loads_through_its_setup_file_with_fixations_in_their_boxes(
    script, root, tmp_path, corpus
):
    out = tmp_path / "out"
    assert (
        script.main(["--eyegenbench", str(root), "--corpus", corpus, "--out", str(out)])
        == 0
    )
    folder = out / corpus
    assert {p.name for p in folder.iterdir()} == {
        "fixations.csv",
        "words.csv",
        "setup.json",
        "README.md",
    }
    loaded = _load(folder)
    fixations, words = loaded.fixations, loaded.words
    assert fixations["participant_id"].nunique() == 1
    assert fixations["trial_id"].nunique() == 1
    on_words = fixations.dropna(subset=["word_id"])
    assert len(on_words) == 2  # the fixation off the text has no word
    boxes = words.drop_duplicates("word_id").set_index("word_id")
    box = boxes.loc[on_words["word_id"]].reset_index()
    x, y = on_words["x"].to_numpy(), on_words["y"].to_numpy()
    assert ((x >= box["x"]) & (x <= box["x"] + box["width"])).all()
    assert ((y >= box["y"]) & (y <= box["y"] + box["height"])).all()


def test_the_setup_file_carries_the_published_screen(script, root, tmp_path):
    out = tmp_path / "out"
    script.main(["--eyegenbench", str(root), "--all", "--out", str(out)])
    emtec = read_setup_file(out / "EMTeC" / "setup.json").recording
    assert emtec is not None
    assert (emtec.canvas_width, emtec.canvas_height) == (1280, 1024)
    provo = read_setup_file(out / "Provo" / "setup.json").recording
    assert provo is not None
    assert (provo.canvas_width, provo.canvas_height) == (1600, 900)


def test_provo_keeps_one_box_per_text_and_word_and_its_accents(script, root, tmp_path):
    out = tmp_path / "out"
    script.main(["--eyegenbench", str(root), "--corpus", "Provo", "--out", str(out)])
    words = pd.read_csv(out / "Provo" / "words.csv")
    assert words[["Text_ID", "IA_ID"]].value_counts().max() == 1
    assert words["IA_LABEL"].tolist() == ["Ñame", "two."]
    fixations = pd.read_csv(out / "Provo" / "fixations.csv")
    assert "UNUSED" not in fixations
    assert fixations["CURRENT_FIX_INTEREST_AREA_INDEX"].isna().tolist() == [
        False,
        False,
        True,
    ]


def test_ggtg_pages_are_screens_of_one_story(script, root, tmp_path):
    out = tmp_path / "out"
    script.main(["--eyegenbench", str(root), "--corpus", "GGTG", "--out", str(out)])
    loaded = _load(out / "GGTG")
    assert loaded.fixations["trial_id"].unique().tolist() == ["fish-pos"]
    assert sorted(loaded.fixations["screen_id"].astype(int).unique()) == [0, 1]
    assert "Why" not in set(loaded.words["text"])


def test_list_names_what_is_not_downloaded(script, root, capsys):
    (
        root
        / "code"
        / "data"
        / "Provo"
        / "downloads"
        / "Provo_Corpus-Eyetracking_Data.csv"
    ).unlink()
    assert script.main(["--eyegenbench", str(root), "--list"]) == 0
    listed = capsys.readouterr().out
    assert "Provo: missing Provo_Corpus-Eyetracking_Data.csv" in listed
    assert "EMTeC: ready" in listed


def test_every_corpus_has_a_fixture(script):
    assert set(_BUILDERS) == set(script.CORPORA)


@pytest.mark.parametrize(
    ("corpus", "gone"),
    [
        ("EMTeC", "unique_aois"),
        ("CoLAGaze", "fixations.zip"),
        ("GGTG", "aois.zip"),
    ],
)
def test_a_missing_archive_is_listed_and_all_skips_that_corpus(
    script, root, tmp_path, capsys, corpus, gone
):
    path = root / "code" / "data" / corpus / "downloads" / gone
    if path.is_dir():
        for member in path.iterdir():
            member.unlink()
        path.rmdir()
    else:
        path.unlink()
    script.main(["--eyegenbench", str(root), "--list"])
    assert f"{corpus}: missing" in capsys.readouterr().out
    out = tmp_path / "out"
    assert script.main(["--eyegenbench", str(root), "--all", "--out", str(out)]) == 0
    assert not (out / corpus).exists()
    assert len(list(out.iterdir())) == len(_BUILDERS) - 1


def test_a_named_corpus_that_is_not_downloaded_is_refused(script, root, tmp_path):
    (root / "code" / "data" / "CoLAGaze" / "downloads" / "coordinates2.csv").unlink()
    with pytest.raises(SystemExit):
        script.main(
            ["--eyegenbench", str(root), "--corpus", "CoLAGaze", "--out", str(tmp_path)]
        )


def test_the_eyegenbench_folder_must_be_named(script, monkeypatch, tmp_path):
    monkeypatch.delenv("EYEGENBENCH_DIR", raising=False)
    with pytest.raises(SystemExit):
        script.main(["--all"])
    with pytest.raises(SystemExit):
        script.main(["--eyegenbench", str(tmp_path), "--all"])


def test_add_puts_each_corpus_in_the_apps_list_with_its_word_boxes(
    script, root, tmp_path, cache
):
    out = tmp_path / "out"
    args = ["--eyegenbench", str(root), "--all", "--out", str(out), "--add"]
    assert script.main([*args, "--prefix", "Local · "]) == 0
    names = {d["name"]: d for d in api.cache_status()["datasets"]}
    assert set(names) == {f"Local · {c}" for c in _BUILDERS}
    assert names["Local · Provo"]["rows"]["fixations"] == 3
    assert names["Local · Provo"]["rows"]["words"] > 0
    # A second run replaces only when asked to.
    with pytest.raises(SystemExit):
        script.main([*args, "--prefix", "Local · "])
    assert script.main([*args, "--prefix", "Local · ", "--replace"]) == 0
