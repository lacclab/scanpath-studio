"""*File format*, *Missing-value codes* and *Remove repeated rows* on the add
screen and on ✏️ Edit dataset, over real uploads."""

from __future__ import annotations

import io
import json
import zipfile

import pandas as pd
import pytest

from scanpath_studio.dataio import metadata
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.ui import app
from scanpath_studio.ui.wizard import _wizard_setup_config
from tests.conftest import (
    APP_SCRIPT,
    answer_setup_step,
    editor_key,
    open_dataset_editor,
    pin_data_view,
    widget_named,
)

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

_COLUMNS = "participant trial fixation_index start_time duration x y"
#: Two readings of four fixations; the third of each has no position, and the
#: second reading is in the file twice.
_ROWS = [
    f"{reader} t1 {i + 1} {i * 250} 200 {-99 if i == 2 else 100 + 40 * i} "
    f"{-99 if i == 2 else 50}"
    for reader in ("s1", "s2")
    for i in range(4)
]
_FIXATIONS = "\n".join([_COLUMNS, *_ROWS, *_ROWS[4:]]) + "\n"
_WORDS = "trial,word_id,word,x,y,width,height\nt1,1,ספר,90,40,60,30\n"


def _run(at):
    at.run(timeout=60)
    assert not at.exception, f"Streamlit exceptions: {at.exception}"
    return at


def _wizard():
    at = AppTest.from_file(APP_SCRIPT)
    at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
    at.session_state["_show_upload_wizard"] = True
    at.session_state["setup_complete"] = False
    pin_data_view(at)
    answer_setup_step(at)
    return _run(at)


def _upload(at, table: str, name: str, content: bytes):
    at.file_uploader(key=f"col_map_{table}_upload").upload(name, content)
    return _run(at)


def _click(at, label: str):
    widget_named(at.button, label).click()
    return _run(at)


def _said(at) -> str:
    return "\n".join([w.value for w in at.warning] + [c.value for c in at.caption])


def _setup_file(at, monkeypatch) -> dict:
    from scanpath_studio.ui import wizard

    with monkeypatch.context() as patch:
        patch.setattr(wizard.st, "session_state", at.session_state)
        return _wizard_setup_config()


def test_codes_and_copies_are_named_cleaned_and_kept_with_the_dataset(monkeypatch):
    at = _upload(_wizard(), "fix", "fixations.txt", _FIXATIONS.encode())
    said = _said(at)
    assert "-99 (6 times in `x`, `y`) looks like a code" in said
    assert "4 rows repeat an earlier row exactly" in said
    _click(at, "Read -99 as missing")
    assert "6 cells with `-99` read as missing" in _said(at)
    widget_named(at.checkbox, "Remove repeated rows").check()
    _run(at)
    assert "4 repeated rows left out" in _said(at)

    # The setup file holds both, as numbers and as a switch.
    mapping = _setup_file(at, monkeypatch)["column_mapping"]
    assert mapping["col_map_fix_missing_codes"] == [-99]
    assert mapping["col_map_fix_drop_repeated_rows"] is True
    # What was left alone is not in it.
    assert not {k for k in mapping if k.endswith(("_encoding", "_delimiter"))}

    at.button(key="wizard_finalize").click()
    _run(at)
    (entry,) = at.session_state["_datasets"].values()
    fixations = entry["fixations"]
    assert len(fixations) == 8
    assert fixations["x"].isna().sum() == fixations["y"].isna().sum() == 2
    assert entry["schemas"]["fixations"]["missing_codes"] == [-99]
    recipe = entry["source_recipe"]["schemas"]["fixations"]
    assert recipe["missing_codes"] == [-99] and recipe["drop_repeated_rows"] is True


def test_copies_can_stay_and_nothing_is_said_of_a_clean_table():
    at = _upload(_wizard(), "fix", "fixations.txt", _FIXATIONS.encode())
    at.button(key="wizard_finalize").click()
    _run(at)
    (entry,) = at.session_state["_datasets"].values()
    assert len(entry["fixations"]) == 12

    clean = "\n".join([_COLUMNS, *(r for r in _ROWS if "-99" not in r)])
    at = _upload(_wizard(), "fix", "fixations.txt", clean.encode())
    assert not [c for c in at.checkbox if c.label == "Remove repeated rows"]
    assert "looks like a code" not in _said(at)


def test_a_file_without_column_names_is_read_from_its_first_row():
    at = _upload(_wizard(), "fix", "fixations.dat", "\n".join(_ROWS).encode())
    assert "The column names look like data" in _said(at)
    _click(at, "Read the first row as data")
    assert at.session_state["col_map_fix_header"] == [
        f"column_{i}" for i in range(1, 8)
    ]
    assert "8 fixations" in _said(at)
    # The setting describes these files, so it goes with them.
    at.file_uploader(key="col_map_fix_upload").set_value([])
    _run(at)
    assert "col_map_fix_first_row_names" not in at.session_state


def test_the_text_encoding_can_be_set(monkeypatch):
    at = _upload(_wizard(), "words", "words.csv", _WORDS.encode("cp1255"))
    assert "isn't UTF-8" in _said(at)
    widget_named(at.selectbox, "Text encoding").set_value("cp1255")
    _run(at)
    assert "isn't UTF-8" not in _said(at)
    rows = [f.value for f in at.dataframe if "word" in f.value.columns]
    assert rows and all(f["word"].tolist() == ["ספר"] for f in rows)
    mapping = _setup_file(at, monkeypatch)["column_mapping"]
    assert mapping["col_map_words_encoding"] == "cp1255"


def test_a_setup_file_fills_the_controls():
    at = _wizard()
    at.session_state["col_map_fix_missing_codes"] = [-99, -5]
    at.session_state["col_map_fix_delimiter"] = " "
    _upload(at, "fix", "fixations.txt", _FIXATIONS.encode())
    codes = at.multiselect(key=editor_key(at, "col_map_fix_missing_codes"))
    assert codes.value == ["-99", "-5"]
    assert "No number column holds `-5`" in _said(at)
    assert at.selectbox(key=editor_key(at, "col_map_fix_delimiter")).value == " "


def test_an_encoding_no_one_knows_is_said_and_can_be_changed():
    at = _wizard()
    at.session_state["col_map_fix_encoding"] = "klingon"
    _upload(at, "fix", "fixations.txt", _FIXATIONS.encode())
    assert any("klingon" in e.value for e in at.error)
    widget_named(at.selectbox, "Text encoding").set_value("")
    _run(at)
    assert not at.error
    assert "12 fixations" in _said(at)


def test_editing_a_dataset_changes_how_its_files_are_cleaned():
    at = _upload(_wizard(), "fix", "fixations.txt", _FIXATIONS.encode())
    at.button(key="wizard_finalize").click()
    _run(at)
    (name,) = at.session_state["_datasets"]
    open_dataset_editor(at)
    prefix = f"remap_{name}_fixations"
    codes = at.multiselect(key=editor_key(at, f"{prefix}_missing_codes"))
    assert codes.value == []
    codes.set_value(["-99"])
    at.checkbox(key=editor_key(at, f"{prefix}_drop_repeated_rows")).check()
    _run(at)
    next(b for b in at.button if "Save changes" in b.label).click()
    _run(at)
    entry = at.session_state["_datasets"][name]
    assert len(entry["fixations"]) == 8
    assert entry["fixations"]["x"].isna().sum() == 2
    assert entry["schemas"]["fixations"]["missing_codes"] == [-99]


def test_a_table_added_while_editing_takes_a_file_format():
    at = _upload(_wizard(), "fix", "fixations.txt", _FIXATIONS.encode())
    at.button(key="wizard_finalize").click()
    _run(at)
    (name,) = at.session_state["_datasets"]
    open_dataset_editor(at)
    at.file_uploader(key=f"remap_add_upload_{name}_words").upload(
        "words.csv", _WORDS.encode("cp1255")
    )
    _run(at)
    key = f"remap_{name}_words_add_encoding"
    at.selectbox(key=editor_key(at, key)).set_value("cp1255")
    _run(at)
    next(b for b in at.button if "Save changes" in b.label).click()
    _run(at)
    entry = at.session_state["_datasets"][name]
    assert set(entry["words"]["text"]) == {"ספר"}
    assert entry["schemas"]["words"]["encoding"] == "cp1255"
    assert isinstance(entry["fixations"], pd.DataFrame)


#: Blank lines that bring a small table past half of a 1 MB limit.
_PADDING = "\n" * 600_000
_READERS = "participant_id,age\np1,30\n"


def _refused(at) -> list[str]:
    """The files refused for the server's upload limit."""
    return [
        e.value.split("**")[1]
        for e in at.error
        if "files would come to 2 MB unzipped, over" in e.value
    ]


def _metadata(at, *files: tuple[str, str]):
    box = at.file_uploader(key="participant_metadata_upload")
    box.set_value([(name, text.encode(), "text/csv") for name, text in files])
    return _run(at)


def test_the_tables_of_a_new_dataset_share_the_upload_limit(monkeypatch):
    """A file that would pass the limit is refused. It takes no room, and what
    was read before it stays."""
    from scanpath_studio.shared.constants import UPLOAD_LIMIT_ENV

    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    at = _upload(_wizard(), "fix", "fixations.txt", (_FIXATIONS + _PADDING).encode())
    at = _upload(at, "words", "words.csv", (_WORDS + _PADDING).encode("cp1255"))
    assert _refused(at) == ["words.csv"]
    at = _metadata(at, ("readers.csv", _READERS))
    assert _refused(at) == ["words.csv"], "a small table still fits"

    # More files in a box that was read: only that box is refused.
    at = _metadata(at, ("readers.csv", _READERS), ("more.csv", _READERS + _PADDING))
    assert _refused(at) == ["words.csv", "readers.csv, more.csv"]
    assert "12 fixations" in _said(at)
    # Reading a table again keeps its place.
    encoding = editor_key(at, "col_map_fix_encoding")
    at.selectbox(key=encoding).set_value("cp1255")
    assert "12 fixations" in _said(_run(at))
    assert "fixations.txt" not in _refused(at)

    # Removing a file makes room for one that was refused.
    at.file_uploader(key="col_map_fix_upload").set_value([])
    _run(at)
    assert "words.csv" not in _refused(at)


def test_a_file_that_was_read_keeps_its_room_when_its_box_changes(monkeypatch):
    """Even with a refused file waiting in a box drawn before it."""
    from scanpath_studio.shared.constants import UPLOAD_LIMIT_ENV

    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    words = _WORDS.encode("cp1255")
    first = ("id1", "w1.csv", words + b"\n" * 200_000, "text/csv")
    small = ("id2", "w2.csv", words, "text/csv")
    large = ("id3", "w3.csv", words + b"\n" * 900_000, "text/csv")
    at = _wizard()

    def hold(*files):
        # `set_value` would give every file a new id; a browser keeps them.
        box = at.file_uploader(key="col_map_words_upload")
        monkeypatch.setattr(box, "_files", list(files))
        _run(at)
        return _refused(at)

    assert hold(first) == []
    _upload(at, "fix", "fix.txt", (_FIXATIONS + "\n" * 900_000).encode())
    assert _refused(at) == ["fix.txt"]
    assert hold(first, small) == ["fix.txt"]
    assert hold(first) == ["fix.txt"]
    assert hold(first, large) == ["fix.txt", "w1.csv, w3.csv"]
    assert hold(first) == ["fix.txt"]


def test_a_zip_of_both_reports_counts_once(monkeypatch):
    import io
    import zipfile

    from scanpath_studio.shared.constants import UPLOAD_LIMIT_ENV

    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("both.csv", _FIXATIONS + _PADDING)
    at = _upload(_wizard(), "fix", "both.zip", packed.getvalue())
    at = _upload(at, "words", "both.zip", packed.getvalue())
    assert _refused(at) == []


def test_tables_and_metadata_added_while_editing_share_the_upload_limit(monkeypatch):
    from scanpath_studio.shared.constants import UPLOAD_LIMIT_ENV

    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    at = _upload(_wizard(), "fix", "fixations.txt", _FIXATIONS.encode())
    at.button(key="wizard_finalize").click()
    _run(at)
    (name,) = at.session_state["_datasets"]
    open_dataset_editor(at)
    words = at.file_uploader(key=f"remap_add_upload_{name}_words")
    words.upload("words.csv", (_WORDS + _PADDING).encode("cp1255"))
    _run(at)
    gaze = at.file_uploader(key=f"remap_add_upload_{name}_raw_gaze")
    gaze.upload("gaze.csv", (_FIXATIONS + _PADDING).encode())
    _run(at)
    assert _refused(at) == ["gaze.csv"]
    at = _metadata(at, ("readers.csv", _READERS + _PADDING))
    assert sorted(_refused(at)) == ["gaze.csv", "readers.csv"]
    key = f"remap_{name}_words_add_encoding"
    at.selectbox(key=editor_key(at, key)).set_value("cp1255")
    _run(at)
    assert sorted(_refused(at)) == ["gaze.csv", "readers.csv"]


def test_a_table_added_while_editing_refuses_a_zip_over_the_limit(monkeypatch):
    """Refused before it is read, and not opened for a *File format* preview."""
    import io
    import zipfile

    from scanpath_studio.shared.constants import UPLOAD_LIMIT_ENV
    from scanpath_studio.ui import table_options_ui

    # Before the first run: a box's limit is part of its widget's identity.
    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    at = _upload(_wizard(), "fix", "fixations.txt", _FIXATIONS.encode())
    at.button(key="wizard_finalize").click()
    _run(at)
    (name,) = at.session_state["_datasets"]
    open_dataset_editor(at)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("words.csv", _WORDS + "\n" * 1_500_000)
    forms = []
    menu = table_options_ui.file_format_menu
    monkeypatch.setattr(
        table_options_ui,
        "file_format_menu",
        lambda *args, **kw: (forms.append(kw["form"]), menu(*args, **kw)),
    )
    at.file_uploader(key=f"remap_add_upload_{name}_words").upload(
        "words.zip", packed.getvalue()
    )
    _run(at)
    assert any("unzips to 2 MB" in e.value for e in at.error)
    assert forms[-1] is None


def test_the_command_line_reads_and_cleans_a_file_as_told(tmp_path):
    from scanpath_studio import cli

    path = tmp_path / "fixations.dat"
    path.write_text("\n".join([*_ROWS, *_ROWS[4:]]))
    schema = tmp_path / "schema.json"
    fields = ["participant", "trial", "fixation_id", "timestamp", "duration", "x", "y"]
    schema.write_text(
        json.dumps({field: f"column_{i + 1}" for i, field in enumerate(fields)})
    )
    out = tmp_path / "out.zip"
    cli.main(
        [
            *("export", "--fixations", str(path), "--fixation-schema", str(schema)),
            *("--no-header", "--delimiter", "space", "--encoding", "utf-8"),
            *("--missing-code", "-99", "--drop-repeated-rows"),
            *("--formats", "html", "--tables", "fixations", "--combine-trials"),
            *("-o", str(out)),
        ]
    )
    with zipfile.ZipFile(out) as bundle:
        (name,) = [n for n in bundle.namelist() if n.endswith("fixations.csv")]
        exported = pd.read_csv(io.BytesIO(bundle.read(name)))
    assert len(exported) == 8
    assert exported["column_6"].isna().sum() == 2


_ALL_SETTINGS = {
    "missing_codes": [-99],
    "drop_repeated_rows": True,
    "encoding": "cp1255",
    "delimiter": ";",
    "first_row_names": False,
}


def test_starting_from_a_dataset_brings_its_settings():
    from scanpath_studio.ui.wizard import _mapping_keys_from_schemas

    schema = {"trial": "column_1", **_ALL_SETTINGS}
    keys = _mapping_keys_from_schemas({"fixations": schema})
    assert {k: keys[f"col_map_fix_{k}"] for k in _ALL_SETTINGS} == _ALL_SETTINGS


def test_a_second_setup_turns_off_what_the_first_set(monkeypatch):
    from scanpath_studio.ui import url_state

    state = {}
    monkeypatch.setattr(url_state.st, "session_state", state)
    keys = {f"col_map_fix_{k}": v for k, v in _ALL_SETTINGS.items()}
    first = {"col_map_fix_trial": ["t"], **keys}
    url_state.seed_column_mapping(first, overwrite=True)
    assert {k: state[k] for k in keys} == keys
    url_state.seed_column_mapping({"col_map_fix_trial": ["t"]}, overwrite=True)
    assert [state[k] for k in keys] == [None] * len(keys)


def test_the_editors_setup_file_says_how_the_files_were_read():
    from scanpath_studio.ui.dataset_editor import _setup_file_mapping

    stored = {"schemas": {"fixations": {"trial": "column_1", **_ALL_SETTINGS}}}
    pending = {"fixations": {"trial": ["column_1"], "missing_codes": None}}
    mapping, _notes = _setup_file_mapping(pending, stored, from_files={"fixations"})
    assert mapping["col_map_fix_encoding"] == "cp1255"
    assert mapping["col_map_fix_first_row_names"] is False
    # The editor's own answer wins over the stored one.
    assert "col_map_fix_missing_codes" not in mapping


def test_the_code_keeps_the_columns_copies_are_told_by():
    from scanpath_studio.dataio.source_tables import kept_for_copies
    from scanpath_studio.figures.code_snippet import upload_caveats, upload_source

    schema = {"trial": "t", "x": "x", "drop_repeated_rows": True}
    words, fixations = TableKind.WORDS, TableKind.FIXATIONS
    schemas = {words: {"trial": "t", "line_idx": "pupil"}, fixations: schema}
    keep = kept_for_copies(schemas, {fixations: {"pupil", "x"}})
    assert keep == ["pupil"]
    assert kept_for_copies({fixations: {"trial": "t"}}, {fixations: ["pupil"]}) == []
    recipe = {"schemas": {"fixations": schema}, "keep": keep}
    source = upload_source("Mine", recipe, words=False, fixations=True)
    assert source.options["keep_columns"] == ["pupil"]
    assert "keep_columns=['pupil']" in " ".join(upload_caveats(recipe)).replace(
        '"', "'"
    )


def test_the_rows_are_checked_once(monkeypatch):
    """Neither a rerun nor a setting that changes no row checks them again."""
    from scanpath_studio.ui import table_options_ui

    calls = []
    for name in ("repeated_rows", "suspected_codes"):
        check = getattr(table_options_ui, name)
        monkeypatch.setattr(
            table_options_ui,
            name,
            lambda *a, _check=check, _name=name, **k: (
                calls.append(_name) or _check(*a, **k)
            ),
        )
    table_options_ui._c_code_checks.clear()
    table_options_ui._c_copy_checks.clear()
    at = _upload(_wizard(), "fix", "fixations.txt", _FIXATIONS.encode())
    assert {"repeated_rows", "suspected_codes"} <= set(calls)
    _run(at)
    calls.clear()
    _run(at)
    at.session_state["col_map_fix_duration_unit"] = "s"
    _run(at)
    assert calls == []


def test_a_metadata_file_with_no_room_leaves_the_attached_table(monkeypatch):
    from scanpath_studio.shared.constants import UPLOAD_LIMIT_ENV

    monkeypatch.setenv(UPLOAD_LIMIT_ENV, "1")
    at = _upload(_wizard(), "fix", "fixations.txt", _FIXATIONS.encode())
    at = _metadata(at, ("readers.csv", _READERS))
    at.button(key="wizard_finalize").click()
    _run(at)
    attached = metadata.Grain.PARTICIPANT.session_key
    assert at.session_state[attached].source_name == "readers.csv"
    (name,) = at.session_state["_datasets"]
    open_dataset_editor(at)
    at.file_uploader(key=f"remap_add_upload_{name}_words").upload(
        "words.csv", (_WORDS + _PADDING).encode("cp1255")
    )
    _run(at)
    box = at.file_uploader(key=metadata.upload_key("participant", at.session_state))
    box.upload("more.csv", (_READERS + _PADDING).encode())
    _run(at)
    assert _refused(at) == ["more.csv"]
    assert at.session_state[attached].source_name == "readers.csv"
