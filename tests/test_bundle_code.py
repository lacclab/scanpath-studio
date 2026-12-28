"""The code that writes an export bundle: `api.bundle_code`, `scanpath-studio
export --print-code` and Export bundle → *Code for this bundle*.

What the code is held to is that running it writes the ZIP the app would."""

from __future__ import annotations

import hashlib
import io
import re
import shlex
import zipfile
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import scanpath_studio as sps
from scanpath_studio import api, cli
from scanpath_studio.dataio.metadata import Grain
from scanpath_studio.figures import bundle_snippet, export
from scanpath_studio.figures import code_snippet as cs
from scanpath_studio.figures.export_formats import TABLE_FIELDS
from scanpath_studio.ui import export_ui, url_state
from tests.conftest import APP_SCRIPT, SUBTAB_EXPORT, SUBTAB_KEY, editor_key
from tests.test_render_every_option import NON_DEFAULT

_READER = "l7_183"
_TRIALS = (("l7_183", "l7_183_2_1_1_Ele"), ("l37_273", "l37_273_2_2_2_Adv"))
#: HTML needs no browser, so this bundle builds on any machine.
_OPTIONS = sps.ExportOptions(
    include_png=False,
    include_svg=False,
    include_html=True,
    include_fixations=True,
    scope=sps.SomeTrials(_TRIALS),
    screens=("Paragraph",),
)
_UUID = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_DEMO = cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Sample data")


@pytest.fixture(autouse=True)
def _pinned_stamps(monkeypatch):
    monkeypatch.setattr(export, "_local_stamp", lambda: "2026-01-01 00:00 (UTC)")


def _members(data: bytes) -> dict[str, str]:
    """Each member's content hash, the figures' generated element ids aside."""
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        return {
            name: hashlib.sha256(_UUID.sub(b"<id>", bundle.read(name))).hexdigest()
            for name in bundle.namelist()
        }


def _figures_and_tables(data: bytes) -> dict[str, str]:
    return {
        name: digest
        for name, digest in _members(data).items()
        if name.endswith((".html", ".csv"))
    }


def _argv(command: str) -> list[str]:
    program, *argv = shlex.split(command.replace(" \\\n", " "))
    assert program == "scanpath-studio"
    return argv


def _run_python(code: str, folder: Path, monkeypatch) -> bytes:
    monkeypatch.chdir(folder)
    exec(compile(code, "bundle.py", "exec"), {})  # noqa: S102
    return (folder / "bundle.zip").read_bytes()


def _run_cli(code: str, folder: Path, monkeypatch) -> bytes:
    monkeypatch.chdir(folder)
    cli.main(_argv(code))
    return (folder / "bundle.zip").read_bytes()


# ---------------------------------------------------------------------------
# The code writes the bundle it describes
# ---------------------------------------------------------------------------
def test_both_forms_write_the_bundle_they_describe(tmp_path, monkeypatch):
    figure = {"show_heatmap": True, "show_raw_gaze": True, "saccade_color": "#112233"}
    words, fixations = sps.load_sample_data()
    expected = sps.export_bundle(
        words,
        fixations,
        tmp_path / "expected.zip",
        options=replace(_OPTIONS, dataset_name="Sample data"),
        raw_gaze=sps.load_sample_raw_gaze(),
        **figure,
    )
    expected = _members(expected.read_bytes())
    code = {
        flavor: sps.bundle_code(
            options=_OPTIONS, flavor=flavor, output="bundle.zip", **figure
        )
        for flavor in ("python", "cli")
    }
    assert _members(_run_python(code["python"], tmp_path, monkeypatch)) == expected
    (tmp_path / "bundle.zip").unlink()
    assert _members(_run_cli(code["cli"], tmp_path, monkeypatch)) == expected


def test_the_export_command_prints_its_own_code(tmp_path, monkeypatch, capsys):
    """`export --print-code` translates the command it runs."""
    metadata = tmp_path / "readers.csv"
    metadata.write_text("participant_id,group\nl7_183,a\nl37_273,b\n")
    argv = ["export", "--sample", "-o", "bundle.zip", "--formats", "html"]
    argv += ["-p", _READER, "--screens", "Paragraph", "--no-settings-file"]
    argv += ["--participant-metadata", str(metadata), "--illustration"]
    argv += ["--print-code", "both"]
    monkeypatch.chdir(tmp_path)
    cli.main(argv)
    expected = _members((tmp_path / "bundle.zip").read_bytes())
    python, _, command = capsys.readouterr().out.partition("\n\nscanpath-studio ")
    assert _members(_run_python(python, tmp_path, monkeypatch)) == expected
    command = f"scanpath-studio {command}"
    assert _members(_run_cli(command, tmp_path, monkeypatch)) == expected


def test_every_figure_option_has_an_export_flag():
    """Each option `export_bundle` takes is written as a flag `export` takes."""
    one_reading = bundle_snippet._ONE_READING_OPTIONS | set(cs.IMAGE_SLOT)
    settings = {
        name: NON_DEFAULT.get(name, default)
        for name, default in api.figure_options("static").items()
        if name not in one_reading
    }
    code = bundle_snippet.bundle_code(
        _DEMO, cs.ViewRequest(settings=settings), _OPTIONS
    )
    assert code.cli_unsupported == ()
    args = cli._export_parser().parse_args(_argv(code.cli)[1:])
    written = cli._figure_overrides(args)
    changed = {
        name for name, _ in re.findall(r"^    (\w+)=(.*),$", code.python, re.MULTILINE)
    } - {"options", "raw_gaze"}
    assert len(changed) > 60
    assert changed <= written.keys()


def test_an_explicit_code_runs_too(tmp_path, monkeypatch):
    options = replace(_OPTIONS, scope=sps.OneTrial(*_TRIALS[0]))
    for flavor, run in (("python", _run_python), ("cli", _run_cli)):
        code = sps.bundle_code(
            options=options, flavor=flavor, explicit=True, output="bundle.zip"
        )
        assert len(_figures_and_tables(run(code, tmp_path, monkeypatch))) == 3
        (tmp_path / "bundle.zip").unlink()


def _own_files(folder: Path) -> list[str]:
    """Tables of the user's own that need each reading flag: a missing-value
    code, a repeated row, a column beyond the mapping and raw gaze of a
    reader with no other table."""
    rows = {
        "participant_id": ["a", "a", "a", "a"],
        "trial_id": ["t1"] * 4,
        "x": [100, 200, 200, 300],
        "y": [50, 50, 50, 50],
        "duration": [120, 150, 150, -99],
        "start": [0, 200, 200, 400],
        "pupil": [3.1, 3.2, 3.2, 3.3],
    }
    pd.DataFrame(rows).to_csv(folder / "fix.csv", index=False, sep=";")
    samples = {"participant_id": ["c"] * 3, "trial_id": ["t1"] * 3}
    samples |= {"time": [0, 1, 2], "x": [100, 101, 102], "y": [50, 50, 50]}
    pd.DataFrame(samples).to_csv(folder / "gaze.csv", index=False, sep=";")
    return ["export", "--fixations", "fix.csv", "-o", "bundle.zip"]


_READING = ["--delimiter", ";", "--missing-code", "-99", "--drop-repeated-rows"]
_READING += ["--keep-columns", "pupil", "--screen-size", "1000x900"]


@pytest.mark.parametrize(
    "flags",
    [
        ["--formats", "html", "--tables", "fixations"],
        # Reader c is recorded as raw gaze alone, which nothing here draws.
        ["--formats", "html", "--raw-gaze", "gaze.csv", "--no-show-raw-gaze"]
        + ["--trials", "a:t1", "c:t1"],
        # There is no raw gaze to list.
        ["--formats", "none", "--tables", "raw-gaze,fixations"],
    ],
)
def test_your_own_files_are_read_as_the_command_read_them(
    flags, tmp_path, monkeypatch, capsys
):
    argv = [*_own_files(tmp_path), *_READING, *flags, "--print-code", "both"]
    monkeypatch.chdir(tmp_path)
    cli.main(argv)
    expected = _members((tmp_path / "bundle.zip").read_bytes())
    python, _, command = capsys.readouterr().out.partition("\n\nscanpath-studio ")
    assert "Note:" not in python + command
    (tmp_path / "bundle.zip").unlink()
    assert _members(_run_python(python, tmp_path, monkeypatch)) == expected
    (tmp_path / "bundle.zip").unlink()
    command = f"scanpath-studio {command}"
    assert _members(_run_cli(command, tmp_path, monkeypatch)) == expected


def test_printing_the_code_changes_nothing_written(tmp_path, monkeypatch):
    """Raw gaze alone, of a dataset with none: the bundle holds no table, and
    asking for its code does not refuse it."""
    argv = [*_own_files(tmp_path), "--delimiter", ";", "--formats", "none"]
    argv += ["--tables", "raw-gaze", "--no-settings-file"]
    monkeypatch.chdir(tmp_path)
    cli.main(argv)
    plain = _members((tmp_path / "bundle.zip").read_bytes())
    cli.main([*argv, "--print-code", "both"])
    assert _members((tmp_path / "bundle.zip").read_bytes()) == plain


def test_a_folder_is_named_only_when_it_matched(tmp_path):
    """A dataset's own images elsewhere don't stand for the folder's."""
    table = pd.DataFrame({"image_path": [str(tmp_path / "pages" / "a.png"), None]})
    assert url_state._matched_images(str(tmp_path / "pages"), [pd.DataFrame(), table])
    assert not url_state._matched_images(str(tmp_path / "other"), [table])


def test_every_file_reading_flag_is_written_back():
    """A loader keyword `export` sets is one its code writes."""
    flags = ["--merge-character-boxes", "--encoding", "cp1255", "--no-header"]
    argv = ["--words", "w.csv", "-o", "b.zip", *_READING, *flags]
    args = cli._export_parser().parse_args(argv)
    reading = cli._files_reading(args)
    assert reading.keys() == cs.READING_FLAGS.keys() - {"setup_file"}
    source = cs.SnippetSource(
        kind=cs.SOURCE_FILES, label="", options={"words": ["w.csv"], "reading": reading}
    )
    again = cli._export_parser().parse_args([*cs._files_cli(source), "-o", "b.zip"])
    assert cli._files_reading(again) == reading


# ---------------------------------------------------------------------------
# What the code can't say
# ---------------------------------------------------------------------------
def test_a_dataset_the_command_cannot_load_gets_python_alone():
    source = cs.SnippetSource(kind="potec", label="PoTeC", options={"root": "potec"})
    code = bundle_snippet.bundle_code(
        source, cs.ViewRequest(settings=api.figure_options("static")), _OPTIONS
    )
    assert code.cli == "" and code.cli_unsupported == ("the PoTeC dataset",)
    assert "sps.load_potec(" in code.python


def test_what_needs_a_file_or_a_setting_is_noted():
    code = sps.bundle_code(
        source="files",
        options=replace(_OPTIONS, include_raw_gaze=True, include_annotations=True),
    )
    assert "loads `raw_gaze.csv` instead" in code
    assert "read from `annotations.json`" in code
    assert "show_raw_gaze=False" in code  # a table only
    named = sps.bundle_code(annotations="mine.json")
    assert 'annotations="mine.json"'.replace('"', "'") in named
    assert "Note:" not in named


def test_a_name_with_a_comma_is_named_not_split():
    code = bundle_snippet.bundle_code(
        _DEMO,
        cs.ViewRequest(settings=api.figure_options("static")),
        replace(_OPTIONS, screens=("a,b",)),
    )
    assert code.cli_unsupported == ("screens",)
    assert "--screens" not in code.cli
    assert "('a,b',)" in code.python


def test_a_list_too_long_for_a_command_gets_python_alone():
    trials = [(f"reader_{i}", f"trial_{i}") for i in range(2000)]
    code = bundle_snippet.bundle_code(
        _DEMO,
        cs.ViewRequest(settings=api.figure_options("static")),
        replace(_OPTIONS, scope=sps.SomeTrials(trials)),
    )
    assert code.cli == "" and code.cli_unsupported == ("a list of 2,000 trials",)
    assert "('reader_1999', 'trial_1999')," in code.python


def test_no_fields_of_a_table_there_is_not_says_nothing():
    code = sps.bundle_code(options=replace(_OPTIONS, metadata_fields=()), flavor="both")
    assert "metadata" not in code


def test_raw_gaze_alone_is_drawn():
    assert "show_raw_gaze=False" not in sps.bundle_code(source="raw_gaze")


_NOTHING = sps.ExportOptions(
    include_png=False, include_svg=False, include_plot_config=False
)


@pytest.mark.parametrize(
    ("given", "message"),
    [
        ({"options": _NOTHING}, "would be empty"),
        ({"options": sps.ExportOptions(scope=sps.SomeTrials([]))}, "names no trial"),
        ({"options": sps.ExportOptions(metadata_fields=("L1",))}, "no participant"),
        ({"flavor": "r"}, "flavor must be"),
        ({"metadata": {"reader": "x.csv"}}, "metadata takes"),
        ({"selected_words": (1,)}, "one reading's items"),
    ],
)
def test_bundle_code_refuses_what_export_bundle_would(given, message):
    with pytest.raises(ValueError, match=message):
        sps.bundle_code(**given)


# ---------------------------------------------------------------------------
# The listed trials
# ---------------------------------------------------------------------------
def test_some_trials_refuses_a_trial_the_data_lacks(tmp_path):
    words, fixations = sps.load_sample_data()
    options = replace(_OPTIONS, scope=sps.SomeTrials([*_TRIALS, ("nobody", "t")]))
    with pytest.raises(ValueError, match=r"does not have: \('nobody', 't'\)"):
        sps.export_bundle(words, fixations, tmp_path / "b.zip", options=options)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--trials", "no-colon"], "expects PARTICIPANT:TRIAL"),
        (["--trials", "a:b", "-p", "a"], "picks the trials alone"),
    ],
)
def test_the_trials_flag_says_what_it_takes(argv, message):
    with pytest.raises(SystemExit, match=message):
        cli.main(["export", "--sample", "-o", "b.zip", *argv])


def _pool(rows: list[tuple[str, str, str]]) -> export_ui.ExportPool:
    combos = pd.DataFrame(rows, columns=["participant_id", "trial_id", "text_id"])
    return export_ui.ExportPool(combos, pd.DataFrame(), pd.DataFrame(), pd.DataFrame())


_WHOLE = [("a", "a1", "x"), ("a", "a2", "y"), ("b", "b1", "x"), ("b", "b2", "y")]


@pytest.mark.parametrize(
    ("kept", "scope", "expected"),
    [
        (_WHOLE, sps.AllTrials(), sps.AllTrials()),
        (_WHOLE[:3], sps.AllTrials(ignore_filters=True), sps.AllTrials()),
        (_WHOLE[:2], sps.AllTrials(), sps.OneParticipant("a")),
        (_WHOLE[::2], sps.AllTrials(), sps.OneText("x")),
        (_WHOLE[:3], sps.OneParticipant("a"), sps.OneParticipant("a")),
        (
            _WHOLE[:3],
            sps.AllTrials(),
            sps.SomeTrials((("a", "a1"), ("a", "a2"), ("b", "b1"))),
        ),
        (_WHOLE[1:], sps.OneParticipant("a"), sps.SomeTrials((("a", "a2"),))),
    ],
)
def test_filtered_trials_are_named_the_shortest_way(kept, scope, expected):
    assert export_ui._code_scope(scope, _pool(kept), _pool(_WHOLE)) == expected


# ---------------------------------------------------------------------------
# The panel
# ---------------------------------------------------------------------------
def _export_view(**state: object) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
    at.run()
    at.session_state["ui_mode"] = "full"
    at.session_state["bulk_export_code"] = True
    for key, value in state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.mark.timeout(300)
def test_the_panels_code_writes_the_bundle_the_app_builds(tmp_path, monkeypatch):
    """The app's own ZIP, and the ones its Python and its command write, hold
    the same figures and tables."""
    at = _export_view(global_show_heatmap=True, global_show_raw_gaze=True)
    at.multiselect(key=editor_key(at, "filter_participants")).set_value([_READER])
    at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value(["HTML"])
    at.pills(key=editor_key(at, "bulk_export_tabular")).set_value(["Fixations"])
    at.multiselect(key=editor_key(at, "bulk_export_screens")).set_value(["Paragraph"])
    at.run()
    assert not at.exception, at.exception
    code = at.session_state["_bundle_code_current"]
    assert f"scope=sps.OneParticipant('{_READER}')" in code.python
    assert code.caveats == () and code.cli_unsupported == ()
    assert any(code.python in block.value for block in at.code)

    next(b for b in at.button if b.label == "Build export").click()
    at.run()
    assert not at.exception, at.exception
    built = _figures_and_tables(at.session_state["_bulk_export_cache"]["data"])
    assert sum(name.endswith(".html") for name in built) == 12
    name = bundle_snippet.DEFAULT_BUNDLE
    for run, text in ((_run_python, code.python), (_run_cli, code.cli)):
        written = run(text.replace(name, "bundle.zip"), tmp_path, monkeypatch)
        assert _figures_and_tables(written) == built
        (tmp_path / "bundle.zip").unlink()


def _code(at: AppTest) -> cs.ReproductionCode:
    return at.session_state["_bundle_code_current"]


def test_the_panel_opens_beside_shares_code():
    """Share draws its code while its subtab is hidden, with the same two
    controls."""
    at = _export_view(
        share_section="Code", snippet_flavor=url_state._SNIPPET_FLAVORS[1]
    )
    assert any("scanpath-studio export" in block.value for block in at.code)


@pytest.mark.parametrize("key", ["participant_id", "subject"])
def test_an_attached_table_is_read_by_its_own_id_column(key):
    """A table with two columns that would do is keyed by the one picked, and
    the command is written when the loader picks that one itself."""
    readers = ["l37_273", "l7_183"]
    frame = pd.DataFrame({"participant_id": readers, "subject": readers, "L1": "he"})
    table = Grain.PARTICIPANT.build(frame, key, source_name="readers.csv", keys=readers)
    grain = Grain.PARTICIPANT
    at = _export_view(**{grain.session_key: table, grain.raw_key: frame})
    code = _code(at)
    named = key == "subject"
    assert ("id_column='subject'" in code.python) is named
    assert code.cli_unsupported == (
        ("the ID column of `readers.csv`",) if named else ()
    )
    assert "--participant-metadata readers.csv" in code.cli
    fields = next(m for m in at.multiselect if "articipant fields" in m.label)
    fields.set_value([])
    at.run()
    assert not at.exception, at.exception
    assert "metadata" not in _code(at).cli + _code(at).python


def test_an_added_datasets_own_columns_and_missing_samples():
    """The tables keep the columns kept at import, and a table of raw gaze the
    dataset has none of is not asked for."""
    words, fixations = sps.load_sample_data(names="canonical")
    study = {"words": words, "fixations": fixations.assign(pupil=3.0)}
    study["raw_gaze"] = pd.DataFrame()
    at = _export_view(_datasets={"study": study}, data_source_choice="study")
    assert "keep_columns" not in _code(at).python
    tables = at.pills(key=editor_key(at, "bulk_export_tabular"))
    tables.set_value(["Fixations", "Raw gaze"])
    at.run()
    assert not at.exception, at.exception
    assert "keep_columns=['pupil']" in _code(at).python
    assert "--keep-columns pupil" in _code(at).cli
    assert "raw_gaze" not in _code(at).python


def test_trials_of_raw_gaze_alone_need_the_samples():
    def table(*readers: str) -> pd.DataFrame:
        return pd.DataFrame({"participant_id": readers, "trial_id": "t"})

    whole = export_ui.ExportPool(
        table("a", "c"), pd.DataFrame(), table("a"), table("a", "c")
    )
    assert export_ui._needs_samples(whole.combos, whole)
    assert not export_ui._needs_samples(table("a"), whole)


def test_a_very_long_code_is_a_file():
    def script() -> None:
        from scanpath_studio.ui.export_ui import _show_code

        _show_code("x\n" * 3000, language="python", file_name="export_bundle.py")

    at = AppTest.from_function(script).run()
    assert not at.exception and not at.code
    assert "3,001 lines" in at.caption[0].value


def test_the_panel_asks_for_something_to_write():
    at = _export_view()
    at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value([])
    settings_file = next(t for t in at.toggle if "ettings" in t.label)
    settings_file.set_value(False)
    at.run()
    assert not at.exception, at.exception
    assert not any("export_bundle" in block.value for block in at.code)
    assert any("to see the code" in note.value for note in at.caption)


def test_the_note_names_what_the_code_leaves_out():
    settings = {
        "align_algorithm": "Warp",
        "show_stimulus_image": True,
        "stimulus_image_offset_x": 3.0,
    }
    spec = export_ui.BundleSpec(
        canvas_width=1,
        canvas_height=1,
        base_font_size=16,
        font_family="",
        x_field="x",
        y_field="y",
        figure_settings=settings,
    )
    (note,) = export_ui._code_notes(spec, pd.DataFrame(), {})
    assert note == (
        "The code leaves out the drift correction and the stimulus image's alignment."
    )
    metadata = {Grain.TEXT: bundle_snippet.MetadataFile(("texts.csv",))}
    (note,) = export_ui._code_notes(
        replace(spec, figure_settings={}), pd.DataFrame(), metadata
    )
    assert "`texts.csv`" in note


def test_the_table_words_are_the_options_fields():
    names = {
        field for field in vars(sps.ExportOptions()) if field.startswith("include")
    }
    assert set(TABLE_FIELDS.values()) <= names
