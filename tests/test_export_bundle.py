"""The export bundle from a script and from the command line: `api.export_bundle`
and `scanpath-studio export` write the ZIP `export.bulk_export` builds."""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from contextlib import contextmanager
from dataclasses import replace

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio import api, cli
from scanpath_studio.dataio.experimental_setup import SetupSnapshot
from scanpath_studio.figures import export
from scanpath_studio.shared.constants import EXPERIMENTAL_ENV_VAR, SAMPLE_DATA_NAME

#: The demo's first reader, and the screen of each trial its paragraph is on.
_READER = "l7_183"
_PARAGRAPH = ("Paragraph",)
#: HTML needs no browser, so these bundles build on any machine.
_HTML_AND_FIXATIONS = sps.ExportOptions(
    include_png=False,
    include_svg=False,
    include_html=True,
    include_fixations=True,
    scope=sps.OneParticipant(_READER),
    screens=_PARAGRAPH,
)
_UUID = re.compile(rb"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


@pytest.fixture(autouse=True)
def _pinned_stamps(monkeypatch):
    """The README's build time, so two builds of one bundle compare equal."""
    monkeypatch.setattr(export, "_local_stamp", lambda: "2026-01-01 00:00 (UTC)")


def _members(data: bytes) -> dict[str, str]:
    """Each member's content hash, the figures' generated element ids aside."""
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        return {
            name: hashlib.sha256(_UUID.sub(b"<id>", bundle.read(name))).hexdigest()
            for name in bundle.namelist()
        }


def _read(bundle: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        return archive.read(name)


def test_export_bundle_writes_what_bulk_export_builds(tmp_path):
    """The script's ZIP is the writer's own for the request the app makes of
    the same frames: every trial any table has, in the trial picker's order, on
    the recorded screen, the tables under the dataset's column names."""
    from scanpath_studio.ui.trial_picker import build_combo_options_for, combo_source

    data = sps.load_sample_data(names="canonical")
    words, fixations = data
    path = sps.export_bundle(
        words,
        fixations,
        tmp_path / "bundle.zip",
        options=_HTML_AND_FIXATIONS,
        column_names=data.column_names,
        show_heatmap=True,
    )
    request = export.ExportRequest(
        build_combo_options_for(combo_source(fixations, words, composite_cols=()))[0],
        words,
        fixations,
        canvas_width=2560,
        canvas_height=1440,
        base_font_size=16,
        font_family=api._declared_font_family(words, None),
        x_field="x",
        y_field="y",
        settings={
            **api._figure_kwargs({"show_heatmap": True}),
            "illustration_label": "Auto",
            "synthetic_source": False,
            "title_pattern": "",
            "caption_pattern": "",
        },
        column_names=dict(data.column_names),
    )
    expected, progress = export.bulk_export(request, _HTML_AND_FIXATIONS)
    assert not progress.errors
    assert isinstance(expected, bytes)
    assert _members(path.read_bytes()) == _members(expected)
    # The reader's twelve paragraphs: a figure, a settings file and a table each.
    assert sum(name.endswith("figure.html") for name in _members(expected)) == 12


def test_export_bundle_takes_frames_under_their_own_names(tmp_path):
    """Frames loaded under the dataset's own column names carry their map, so
    the bundle is the same as from canonical frames and their map."""
    canonical = sps.load_sample_data(names="canonical")
    own = sps.load_sample_data()
    from_canonical = sps.export_bundle(
        *canonical,
        tmp_path / "canonical.zip",
        options=_HTML_AND_FIXATIONS,
        column_names=canonical.column_names,
    )
    from_own = sps.export_bundle(
        *own, tmp_path / "own.zip", options=_HTML_AND_FIXATIONS
    )
    assert _members(from_own.read_bytes()) == _members(from_canonical.read_bytes())
    table = pd.read_csv(io.BytesIO(_read(from_own.read_bytes(), "index.csv")))
    assert set(table["participant_id"].dropna()) == {_READER}


def test_export_bundle_carries_metadata_and_annotations(tmp_path):
    """Metadata tables go under metadata/, their fields name files, and the
    annotations of the exported trials go into annotations.json."""
    words, fixations = sps.load_sample_data()
    readers = sps.load_participant_metadata(
        pd.DataFrame({"participant_id": [_READER, "l37_273"], "group": ["a", "b"]}),
        participants=fixations,
    )
    trial = "l7_183_2_1_1_Ele"
    notes = pd.DataFrame(
        {
            "participant_id": [_READER, "l37_273"],
            "trial_id": [trial, "l37_273_2_1_1_Ele"],
            "tags": ["Review", "Other"],
        }
    )
    options = replace(
        _HTML_AND_FIXATIONS,
        include_fixations=False,
        include_annotations=True,
        path_pattern="{participants.group}/{trial_id}/{artifact}.{ext}",
    )
    path = sps.export_bundle(
        words,
        fixations,
        tmp_path / "bundle.zip",
        options=options,
        metadata=[readers],
        annotations=notes,
    )
    data = path.read_bytes()
    names = set(_members(data))
    assert f"a/{trial}/screens/screen-003-Paragraph/figure.html" in names
    participants = pd.read_csv(io.BytesIO(_read(data, "metadata/participants.csv")))
    assert participants.to_dict("records") == [
        {"participant_id": _READER, "group": "a"}
    ]
    kept = json.loads(_read(data, "annotations.json"))
    assert [(r["participant_id"], r["trial_id"]) for r in kept["annotations"]] == [
        (_READER, trial)
    ]


@pytest.mark.parametrize("explicit", [False, True])
def test_bundle_matches_the_standalone_image_and_illustration_label(
    tmp_path, monkeypatch, explicit
):
    from PIL import Image

    image = tmp_path / "stimulus.png"
    Image.new("RGB", (16, 12)).save(image)
    data = sps.load_sample_data(names="canonical")
    words, fixations = data
    words = words.assign(image_path=str(image), image_x=17, image_y=23)
    options = replace(
        _HTML_AND_FIXATIONS, scope=sps.OneTrial(_READER, "l7_183_2_1_1_Ele")
    )
    settings = {
        "show_stimulus_image": True,
        "stimulus_image_opacity": 0.4,
        "illustration_reasons": ["custom"] if explicit else [],
    }
    if explicit:
        settings.update(
            stimulus_image=str(image),
            stimulus_image_size=(44, 55),
            stimulus_image_origin=(7, 8),
        )
    expected = sps.plot_scanpath(
        words,
        fixations,
        participant=_READER,
        trial=options.scope.trial,
        screen="Paragraph",
        column_names=data.column_names,
        **settings,
    )
    built = []
    build = export.make_scanpath_figure

    def capture(*args, **kwargs):
        fig = build(*args, **kwargs)
        built.append(fig)
        return fig

    monkeypatch.setattr(export, "make_scanpath_figure", capture)
    sps.export_bundle(
        words,
        fixations,
        tmp_path / "bundle.zip",
        options=options,
        column_names=data.column_names,
        **settings,
    )
    (actual,) = built
    assert len(actual.layout.images) == 1
    assert actual.layout.images == expected.layout.images
    assert actual.layout.images[0].opacity == 0.4
    assert [a.text for a in actual.layout.annotations if "Illustration" in a.text] == [
        a.text for a in expected.layout.annotations if "Illustration" in a.text
    ]


def test_bundle_skips_excluded_annotations_without_reading_them(tmp_path):
    words, fixations = sps.load_sample_data()
    options = replace(_HTML_AND_FIXATIONS, include_html=False)
    path = sps.export_bundle(
        words,
        fixations,
        tmp_path / "bundle.zip",
        options=options,
        annotations=tmp_path / "unread.json",
    )
    assert "annotations.json" not in _members(path.read_bytes())


@pytest.mark.parametrize(
    "override", [{"show_connectors": True}, {"connector_y": [33, 65]}]
)
def test_bundle_names_per_reading_connector_options(tmp_path, override):
    words, fixations = sps.load_sample_data()
    with pytest.raises(ValueError, match="show_connectors and connector_y"):
        sps.export_bundle(words, fixations, tmp_path / "bundle.zip", **override)


def test_the_settings_file_states_the_setup_the_request_carries():
    """Each figure's settings file records the dataset's setup it is given,
    and none when it is given none (a script's frames)."""
    words, fixations = sps.load_sample_data(names="canonical")
    snapshot = SetupSnapshot(canvas_width=1920, canvas_height=1080)
    request = export.ExportRequest(
        pd.DataFrame({"participant_id": [_READER], "trial_id": ["l7_183_2_1_1_Ele"]}),
        words,
        fixations,
        canvas_width=2560,
        canvas_height=1440,
        base_font_size=16,
        font_family="monospace",
        x_field="x",
        y_field="y",
        settings={},
        setup=snapshot,
    )
    options = replace(_HTML_AND_FIXATIONS, scope=sps.AllTrials())
    for setup, expected in ((snapshot, snapshot.to_dict()), (None, None)):
        data, _ = export.bulk_export(replace(request, setup=setup), options)
        assert isinstance(data, bytes)
        config = next(
            json.loads(_read(data, name))
            for name in _members(data)
            if name.endswith("plot_config.json")
        )
        assert config.get("experimental_setup") == expected


def test_a_script_bundle_of_every_trial_says_it_holds_the_whole_dataset(tmp_path):
    """A script has no trial filters, so its every-trial bundle's README states
    the whole dataset, and the demo named as the app names it is cited."""
    words, fixations = sps.load_sample_data()
    path = sps.export_bundle(
        words,
        fixations,
        tmp_path / "bundle.zip",
        options=sps.ExportOptions(
            include_png=False,
            include_svg=False,
            screens=_PARAGRAPH,
            dataset_name=SAMPLE_DATA_NAME,
        ),
    )
    readme = _read(path.read_bytes(), "README.md").decode()
    assert "- Trials: the whole dataset" in readme
    assert "please cite Scanpath Studio and OneStop" in readme


def test_a_bundle_named_as_a_saved_dataset_of_yours_cites_no_corpus(
    tmp_path, monkeypatch
):
    """A dataset saved on this computer under the sample data's name, before
    the name was reserved, is the user's own: a script's bundle naming it
    cites only the software."""
    from scanpath_studio.dataio import persistence
    from scanpath_studio.shared.documents import envelope

    root = tmp_path / "cache"
    root.mkdir()
    stored = {"datasets": {"sample data": {}}, "session": {}}
    (root / "manifest.json").write_text(
        json.dumps(envelope(persistence.RECOVERY_CACHE, stored)), encoding="utf-8"
    )
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    words, fixations = sps.load_sample_data()
    path = sps.export_bundle(
        words,
        fixations,
        tmp_path / "bundle.zip",
        options=sps.ExportOptions(
            include_png=False,
            include_svg=False,
            screens=_PARAGRAPH,
            scope=sps.OneParticipant(_READER),
            dataset_name=SAMPLE_DATA_NAME,
        ),
    )
    readme = _read(path.read_bytes(), "README.md").decode()
    assert "please cite Scanpath Studio:" in readme
    assert "OneStop" not in readme


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (replace(_HTML_AND_FIXATIONS, scope=sps.OneParticipant("nobody")), "scope"),
        (replace(_HTML_AND_FIXATIONS, screens=("Nowhere",)), "screens"),
        (replace(_HTML_AND_FIXATIONS, include_annotations=True), "annotations="),
        (
            sps.ExportOptions(
                include_png=False, include_svg=False, include_plot_config=False
            ),
            "would be empty",
        ),
        (
            replace(_HTML_AND_FIXATIONS, table_format="xlsx"),
            "table_format is .csv., .parquet. or .both.; got .xlsx.",
        ),
        (replace(_HTML_AND_FIXATIONS, png_scale=8), "png_scale is 1 to 4"),
        (replace(_HTML_AND_FIXATIONS, dpi=10), "dpi is 50 to 1200"),
        (replace(_HTML_AND_FIXATIONS, metadata_fields=("group",)), "no participant"),
    ],
)
def test_export_bundle_refuses_a_bundle_it_cannot_build(tmp_path, options, message):
    words, fixations = sps.load_sample_data()
    with pytest.raises(ValueError, match=message):
        sps.export_bundle(words, fixations, tmp_path / "bundle.zip", options=options)
    assert list(tmp_path.iterdir()) == []


def test_export_bundle_refuses_a_metadata_field_its_table_lacks(tmp_path):
    words, fixations = sps.load_sample_data()
    readers = sps.load_participant_metadata(
        pd.DataFrame({"participant_id": [_READER], "group": ["a"]}),
        participants=fixations,
    )
    options = replace(_HTML_AND_FIXATIONS, metadata_fields=("group", "age"))
    with pytest.raises(ValueError, match="no field 'age'; it has group"):
        sps.export_bundle(
            words, fixations, tmp_path / "b.zip", options=options, metadata=[readers]
        )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("scope", _READER, "OneParticipant"),
        ("screens", "Paragraph", r"tuple of names, such as \('Paragraph',\)"),
        ("trial_metadata_fields", "condition", "trial_metadata_fields is a tuple"),
    ],
)
def test_export_bundle_refuses_an_option_of_the_wrong_kind(
    tmp_path, field, value, message
):
    words, fixations = sps.load_sample_data()
    options = replace(_HTML_AND_FIXATIONS, **{field: value})
    with pytest.raises(TypeError, match=message):
        sps.export_bundle(words, fixations, tmp_path / "b.zip", options=options)
    assert list(tmp_path.iterdir()) == []


def test_export_bundle_refuses_an_unknown_option_and_a_path_that_is_no_zip(
    tmp_path,
):
    words, fixations = sps.load_sample_data()
    with pytest.raises(TypeError, match="show_heatmap"):
        sps.export_bundle(words, fixations, tmp_path / "b.zip", show_heatmapp=True)
    with pytest.raises(ValueError, match=".zip"):
        sps.export_bundle(words, fixations, tmp_path / "bundle.tar")


def test_export_bundle_warns_about_figures_that_failed(tmp_path, monkeypatch):
    """A figure that fails is listed in index.csv and named in a warning; the
    rest of the bundle is written."""

    @contextmanager
    def no_browser(_native_readings):
        def render(fig, fmt, width, height, scale):
            raise RuntimeError("no Chrome")

        yield render

    monkeypatch.setattr(export, "_figure_renderer", no_browser)
    words, fixations = sps.load_sample_data()
    options = replace(_HTML_AND_FIXATIONS, include_svg=True)
    with pytest.warns(UserWarning, match="index.csv"):
        path = sps.export_bundle(words, fixations, tmp_path / "b.zip", options=options)
    names = set(_members(path.read_bytes()))
    assert any(name.endswith("figure.html") for name in names)
    assert not any(name.endswith("figure.svg") for name in names)
    # The command writes the bundle all the same, and fails naming the list.
    written = tmp_path / "cli.zip"
    with pytest.raises(SystemExit, match=f"index.csv in {written.name}"):
        cli.main(
            ["export", "--sample", "-o", str(written), "-p", _READER, "--screens"]
            + ["Paragraph", "--formats", "html,svg", "--tables", "fixations"]
        )
    assert _members(written.read_bytes()).keys() == names


def test_the_export_command_writes_the_api_bundle(tmp_path):
    """`scanpath-studio export` is `export_bundle` with its flags."""
    words, fixations = sps.load_sample_data()
    expected = sps.export_bundle(
        words,
        fixations,
        tmp_path / "api.zip",
        options=replace(
            _HTML_AND_FIXATIONS,
            combine_trials=True,
            title_pattern="{participant_id} · {trial_id}",
            dataset_name=SAMPLE_DATA_NAME,
        ),
        show_heatmap=True,
    )
    written = tmp_path / "cli.zip"
    cli.main(
        [
            "export",
            "--sample",
            "-o",
            str(written),
            "--formats",
            "html",
            "--tables",
            "fixations",
            "--combine-trials",
            "-p",
            _READER,
            "--screens",
            "Paragraph",
            "--title-pattern",
            "{participant_id} · {trial_id}",
            "--heatmap",
        ]
    )
    assert _members(written.read_bytes()) == _members(expected.read_bytes())


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["-t", "l7_183_2_1_1_Ele"], "pass -p too"),
        (["--text", "x", "-p", _READER], "two ways"),
        (["--formats", "webm"], "--formats: unknown webm"),
        (["--tables", "saccades"], "--tables: unknown saccades"),
        (["--formats", "none", "--no-settings-file"], "would be empty"),
        (["--participant-metadata-fields", "group"], "needs --participant-metadata"),
        (["--grow-fixations"], "grow_fixations changes only the replay videos"),
        (["--playback-speed", "2"], "playback_speed changes only the replay videos"),
    ],
)
def test_the_export_command_says_what_it_cannot_do(tmp_path, argv, message):
    with pytest.raises(SystemExit, match=message):
        cli.main(["export", "--sample", "-o", str(tmp_path / "b.zip"), *argv])
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--title", "x"], "--title: render's, not export's.*--title-pattern"),
        (["--scale=3"], "--scale: .*use --png-scale for --scale"),
        (["--no-autoplay"], "--no-autoplay: render's, not export's"),
        (["--video-scale", "3"], "--video-scale: 3 is not 0.5 to 2"),
        (["-o", "x.png"], "--output.*.zip"),
        (["--width-mm", "80", "--dpi", "5000"], "--dpi: 5000 is not 50 to 1200"),
        (["--width-mm", "0"], "--width-mm: 0 is not 1 to 1000"),
    ],
)
def test_the_export_command_names_the_flag_a_bundle_takes(
    tmp_path, capsys, argv, message
):
    """render's flags that a bundle does under its own name, or not at all,
    are refused by name rather than as unknown."""
    with pytest.raises(SystemExit):
        cli.main(["export", "--sample", "-o", str(tmp_path / "b.zip"), *argv])
    assert re.search(message, capsys.readouterr().err)
    assert list(tmp_path.iterdir()) == []


def test_the_export_command_leaves_out_the_drift_correction(
    tmp_path, capsys, monkeypatch
):
    """The bundle takes the experimental drift correction from the app alone,
    so the command refuses it even while it is on."""
    monkeypatch.setenv(EXPERIMENTAL_ENV_VAR, "1")
    with pytest.raises(SystemExit):
        cli.main(
            ["export", "--sample", "-o", str(tmp_path / "b.zip")]
            + ["--drift-correction", "chain"]
        )
    assert "--drift-correction: render's, not export's" in capsys.readouterr().err


def test_a_bundle_hashes_each_of_the_callers_tables_once(tmp_path, monkeypatch):
    """Every reading is sliced out of the caller's own tables, which nothing
    registered: each is hashed once for the bundle, not again per reading."""
    from scanpath_studio.dataio import data as data_module

    words, fixations = (frame.copy() for frame in sps.load_sample_data())
    hashed: list[int] = []
    real = data_module._compute_frame_fingerprint

    def counting(frame):
        hashed.append(len(frame))
        return real(frame)

    monkeypatch.setattr(data_module, "_compute_frame_fingerprint", counting)
    path = sps.export_bundle(
        words, fixations, tmp_path / "bundle.zip", options=_HTML_AND_FIXATIONS
    )
    figures = sum(name.endswith("figure.html") for name in _members(path.read_bytes()))
    assert figures == 12
    assert hashed.count(len(words)) == 1
    assert hashed.count(len(fixations)) == 1


def test_a_bundle_by_text_is_refused_when_text_ids_are_only_trial_ids(tmp_path):
    """Without a mapped Text ID each reading's text id is its own trial id, so
    the API and ``export --text`` refuse, as the app's Export does."""
    from scanpath_studio.dataio.data import TEXT_ID_MAPPED

    words, fixations = sps.load_sample_data(names="canonical")
    unmapped = [frame.assign(**{TEXT_ID_MAPPED: False}) for frame in (words, fixations)]
    trial = str(fixations["trial_id"].iloc[0])
    options = replace(_HTML_AND_FIXATIONS, scope=sps.OneText(trial))
    with pytest.raises(ValueError, match="map no Text ID"):
        sps.export_bundle(*unmapped, tmp_path / "b.zip", options=options)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("combine", [True, False])
@pytest.mark.parametrize("multipart", [True, False])
@pytest.mark.parametrize("second", ["s", "other", None])
def test_each_input_fixation_is_exported_once(tmp_path, combine, multipart, second):
    from collections import Counter

    from scanpath_studio.ui.trial_picker import build_combo_options_for

    raw = pd.DataFrame(
        dict(
            participant_id="p",
            trial_id="t",
            text_id=["s", second, second],
            x=[20, 110, 110],
            y=30,
            duration_ms=[130, 200, 200],
            timestamp_ms=[0, 200, 200],
        )
    )
    if multipart:
        raw = raw.assign(screen_id=["A", "B", "B"], screen_index=[1, 2, 2])
    words, fixations = api.load_scanpath_data(None, raw, names="canonical")
    options = sps.ExportOptions(
        include_png=False,
        include_svg=False,
        include_plot_config=False,
        include_fixations=True,
        combine_trials=combine,
    )
    path = api.export_bundle(words, fixations, tmp_path / "out.zip", options=options)
    with zipfile.ZipFile(path) as bundle:
        names = [
            n for n in bundle.namelist() if "fixations" in n and n.endswith(".csv")
        ]
        actual = pd.concat([pd.read_csv(bundle.open(n)) for n in names])
    columns = ["participant_id", "trial_id", "x", "y", "duration_ms", "timestamp_ms"]
    if multipart:
        columns.append("screen_id")
    assert Counter(actual[columns].itertuples(index=False, name=None)) == Counter(
        raw[columns].itertuples(index=False, name=None)
    )
    assert len(names) == (2 if multipart and not combine else 1)
    combos, labels, _ = build_combo_options_for(fixations)
    assert len(combos) == len(labels) == 1
    if second == "other":
        assert pd.isna(combos.text_id.iloc[0])
        assert labels == ["p / t"]
    else:
        assert combos.text_id.iloc[0] == "s"


@pytest.mark.parametrize("combine", [True, False])
def test_composite_trial_ids_keep_their_fixations_after_reload(tmp_path, combine):
    raw = pd.DataFrame(
        dict(
            reader_id=7,
            text_id="t1",
            TRIAL_INDEX=[3, 1, 3, 1],
            x=[100, 110, 120, 140],
            y=75,
            fixation_duration=200,
        )
    )
    schema = api.propose_schema(raw, "fixations")
    schema["trial"] = ["text_id", "TRIAL_INDEX"]
    words, fixations = api.load_scanpath_data(
        None, raw, fixation_schema=schema, names="canonical"
    )
    options = sps.ExportOptions(
        include_png=False,
        include_svg=False,
        include_fixations=True,
        include_plot_config=False,
        combine_trials=combine,
    )
    path = api.export_bundle(
        words, fixations, tmp_path / "repeats.zip", options=options
    )
    with zipfile.ZipFile(path) as bundle:
        names = [
            n for n in bundle.namelist() if "fixations" in n and n.endswith(".csv")
        ]
        actual = pd.concat([pd.read_csv(bundle.open(n)) for n in names])
    assert len(names) == (1 if combine else 2)
    _, reloaded = api.load_scanpath_data(None, actual, names="canonical")
    for table in (fixations, actual, reloaded):
        assert table.groupby("trial_id").x.apply(sorted).to_dict() == {
            "t1_1": [110, 140],
            "t1_3": [100, 120],
        }
