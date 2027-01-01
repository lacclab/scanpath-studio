"""Replay videos in an export bundle: `ExportOptions.include_mp4` / `include_gif`
from the writer, the API, the command line and the Export panel."""

from __future__ import annotations

import io
import json
import zipfile
from contextlib import contextmanager
from dataclasses import replace

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio import cli
from scanpath_studio.figures import animation_export, export, export_video
from scanpath_studio.figures.export import ExportOptions, ExportRequest, bulk_export
from scanpath_studio.figures.export_status import ExportStatus, progress_caption
from scanpath_studio.figures.figure_fields import FigureSettings
from scanpath_studio.shared import progress
from scanpath_studio.ui.export_ui import BundleSpec
from tests.conftest import APP_SCRIPT, SUBTAB_EXPORT, SUBTAB_KEY, editor_key

_TRIAL = ("l7_183", "l7_183_2_1_6_Ele")
_VIDEOS = ExportOptions(
    include_png=False,
    include_svg=False,
    include_mp4=True,
    video_scale=0.5,
    video_frame_cap=3,
)
#: Turns `_VIDEOS` into options for a bundle without any.
_NO_VIDEOS = {"include_mp4": False, "video_scale": 1.0, "video_frame_cap": None}


def _png(shade: int) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (32, 16), (shade % 256, 0, 0)).save(out, format="PNG")
    return out.getvalue()


class _Browser:
    """Stands in for Chrome: records what each draw asks for."""

    def __init__(self) -> None:
        self.draws: list[tuple[str, float]] = []
        self.figures: list = []
        self.error: Exception | None = None

    @contextmanager
    def renderer(self, _readings):
        def draw(fig, fmt, _width, _height, scale):
            if self.error is not None:
                raise self.error
            self.draws.append((fmt, scale))
            self.figures.append(fig.to_dict())
            return _png(40 * len(self.draws))

        yield draw


@pytest.fixture
def browser(monkeypatch):
    fake = _Browser()
    monkeypatch.setattr(export, "_figure_renderer", fake.renderer)
    return fake


@pytest.fixture
def request_(minimal_combos, minimal_words, minimal_fixations, base_settings):
    return ExportRequest(
        minimal_combos,
        minimal_words,
        minimal_fixations,
        canvas_width=800,
        canvas_height=400,
        base_font_size=14,
        font_family="Arial",
        x_field="x",
        y_field="y",
        settings=base_settings,
    )


def _index(data: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        return pd.read_csv(bundle.open("index.csv"), keep_default_na=False)


def _videos(data: bytes) -> pd.DataFrame:
    index = _index(data)
    return index[index["artifact"] == "replay"]


def test_every_trial_gets_its_replay_in_each_format(browser, request_, monkeypatch):
    """A bundle of videos alone builds no still figure, and draws each video
    from at most the capped number of frames at the chosen size."""

    def no_figure(*_args, **_kwargs):
        raise AssertionError("no still figure was asked for")

    monkeypatch.setattr(export, "make_scanpath_figure", no_figure)
    options = replace(_VIDEOS, include_gif=True)
    data, done = bulk_export(request_, options)
    trials = len(request_.combos)
    rows = _videos(data)
    assert not done.errors
    assert (done.videos_written, done.figures_written) == (2 * trials, 0)
    assert sorted(rows["format"].unique()) == ["gif", "mp4"]
    assert len(rows) == 2 * trials
    assert set(browser.draws) == {("png", 0.5)}
    assert len(browser.draws) == 3 * 2 * trials
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        for row in rows.itertuples():
            head = bundle.read(row.path)[:12]
            assert head.startswith(b"GIF8") or head[4:8] == b"ftyp"
        assert "replay.<format>" in bundle.read("README.md").decode()
    contents = export.bundle_contents(request_, options)
    assert set(rows["path"]) <= {file["Path"] for file in contents.files}
    plan = export.plan_from_counts(trials, trials, options)
    assert export.describe_plan(plan).endswith(f": {2 * trials} videos.")


def test_a_video_is_made_with_the_replays_own_settings(browser, request_):
    """The speed and the trail reach the video and the settings file, and only
    the video's Illustration label names the speed."""
    settings = {**request_.settings, "playback_speed": 2.0, "trail_fixations": True}
    data, _ = bulk_export(
        replace(request_, settings=settings), replace(_VIDEOS, include_png=True)
    )

    def label(figure) -> str:
        texts = [a.get("text", "") for a in figure["layout"].get("annotations", ())]
        return " ".join(text for text in texts if "Illustration" in text)

    still = browser.figures[0]
    video = browser.figures[1]
    assert "playback speed" not in label(still)
    assert "playback speed ×2" in label(video)
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        name = next(n for n in bundle.namelist() if n.endswith("plot_config.json"))
        saved = json.loads(bundle.read(name))["settings"]
    assert saved["playback_speed"] == 2.0 and saved["trail_fixations"] is True


def test_a_trial_with_nothing_to_replay_says_so_and_the_rest_go_on(browser, request_):
    pid, tid = request_.combos[["participant_id", "trial_id"]].iloc[0]
    kept = request_.fixations[
        ~(request_.fixations["participant_id"].eq(pid))
        | ~(request_.fixations["trial_id"].eq(tid))
    ]
    data, done = bulk_export(replace(request_, fixations=kept), _VIDEOS)
    rows = _videos(data)
    failed = rows[rows["status"] == "failed"]
    assert list(failed["trial_id"]) == [tid]
    assert "no fixations to replay" in failed["note"].iloc[0]
    assert done.videos_written == len(request_.combos) - 1
    # Another try would end the same way.
    assert (done.videos_failed, done.retryable_figures) == (1, 0)


def test_start_times_are_estimated_only_when_allowed_and_noted(browser, request_):
    """Fixations without recorded start times are never timed silently."""
    unknown = request_.fixations.drop(columns="timestamp_ms")
    unknown["timestamp_ms"] = unknown.groupby(["participant_id", "trial_id"]).cumcount()
    untimed = replace(request_, fixations=unknown)
    data, done = bulk_export(untimed, _VIDEOS)
    assert done.videos_written == 0 and done.retryable_figures == 0
    assert _videos(data)["note"].str.contains("no recorded start time").all()
    assert not browser.draws
    allowed = {**request_.settings, "estimate_onsets": True}
    data, done = bulk_export(replace(untimed, settings=allowed), _VIDEOS)
    assert done.videos_failed == 0
    assert _videos(data)["note"].str.contains("plays estimated ones").all()


def test_retry_draws_only_the_failed_videos(browser, request_):
    options = replace(_VIDEOS, include_html=True, separable_layers=False)
    browser.error = ValueError("The browser closed")
    first, partial = bulk_export(request_, options)
    trials = len(request_.combos)
    assert (partial.videos_failed, partial.retryable_figures) == (trials, trials)
    assert partial.figures_written == trials
    summary = export.summarize_export(partial, 100)
    assert summary.level == "warning"
    assert f"0 of {trials} videos made" in summary.message or trials == 1
    browser.error = None
    repaired, done = bulk_export(
        request_, options, resume=export.PreviousBundle(first, partial)
    )
    assert len(browser.draws) == 3 * trials
    assert (done.videos_written, done.videos_failed) == (trials, 0)
    assert done.figures_written == trials and done.retryable_figures == 0
    assert list(_videos(repaired)["path"]) == list(_videos(first)["path"])
    assert set(_index(repaired)["status"]) == {"written"}


def test_a_retry_of_videos_builds_no_still_figure(browser, request_, monkeypatch):
    options = replace(_VIDEOS, include_html=True)
    browser.error = ValueError("The browser closed")
    first, partial = bulk_export(request_, options)
    browser.error = None

    def no_figure(*_args, **_kwargs):
        raise AssertionError("the still figures are in the bundle already")

    monkeypatch.setattr(export, "make_scanpath_figure", no_figure)
    _, done = bulk_export(
        request_, options, resume=export.PreviousBundle(first, partial)
    )
    assert (done.videos_failed, done.figures_failed) == (0, 0)


def test_a_clip_no_retry_can_make_is_not_offered_one(browser, request_, monkeypatch):
    def no_word(*_args, **_kwargs):
        raise animation_export.ClipSettingsError("Every movie frame falls outside")

    monkeypatch.setattr(animation_export, "_clip_grid", no_word)
    _, done = bulk_export(request_, _VIDEOS)
    assert done.videos_failed == len(request_.combos)
    assert done.retryable_figures == 0


def test_a_spotlight_on_recorded_samples_estimates_nothing(request_):
    """The note tells a reader that a video's timing is not the recording's, so
    it appears only where fixations are drawn or followed."""
    fixations = request_.fixations.assign(timestamp_ms=[0, 1, 0, 1])
    samples = pd.DataFrame({"x": [1.0, 2.0], "y": [1.0, 2.0], "timestamp_ms": [0, 5]})
    settings = FigureSettings(
        canvas_width=800,
        canvas_height=400,
        base_font_size=14,
        show_fixations=False,
        show_saccades=False,
        gaze_spotlight=True,
        show_raw_gaze=True,
        estimate_onsets=True,
    )
    note = export_video.estimated_times_note
    words, none = request_.words, samples.iloc[:0]
    assert note(words, fixations, samples, settings) == ""
    assert "plays estimated ones" in note(words, fixations, none, settings)


def test_a_hidden_fixation_is_not_counted_among_the_estimated(request_):
    fixations = request_.fixations.head(2).assign(
        timestamp_ms=[0.0, float("nan")], duration_ms=[200, 20]
    )
    settings = FigureSettings(
        canvas_width=800,
        canvas_height=400,
        base_font_size=14,
        estimate_onsets=True,
    )
    hidden = replace(
        settings, fixation_flags={"short": {"mode": "Hide", "threshold": 80}}
    )
    note = export_video.estimated_times_note
    none = pd.DataFrame()
    assert "1 of 2" in note(request_.words, fixations, none, settings)
    assert note(request_.words, fixations, none, hidden) == ""


def test_fixations_that_last_no_time_are_nothing_to_replay(browser, request_):
    still = request_.fixations.groupby("trial_id").head(1).assign(duration_ms=0)
    data, done = bulk_export(replace(request_, fixations=still), _VIDEOS)
    assert _videos(data)["note"].str.contains("nothing to replay").all()
    assert done.retryable_figures == 0


def test_a_playback_setting_dates_only_a_bundle_with_videos():
    spec = BundleSpec(
        canvas_width=800,
        canvas_height=400,
        base_font_size=16,
        font_family="Arial",
        x_field="x",
        y_field="y",
        figure_settings={"show_heatmap": True},
        replay_settings={"playback_speed": 2.0},
    )
    assert spec.settings_for(_VIDEOS)["playback_speed"] == 2.0
    assert "playback_speed" not in spec.settings_for(ExportOptions())


def test_a_shared_server_limits_the_videos_of_one_export(monkeypatch):
    """There a long export keeps other people's waiting."""
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    monkeypatch.setattr(export_video, "served_to_other_machines", lambda: True)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
    at.run()
    at.session_state["ui_mode"] = "full"
    at.run()
    build = next(b for b in at.button if b.label == "Build export")
    assert not build.disabled
    at.pills(key=editor_key(at, "bulk_export_videofmts")).set_value(["MP4"]).run()
    assert not at.exception, at.exception
    build = next(b for b in at.button if b.label == "Build export")
    assert build.disabled
    assert any("at most about 15 min" in warning.value for warning in at.warning)
    at.text_input(key=editor_key(at, "bulk_export_path_pattern")).set_value(
        "{missing}/{artifact}.{ext}"
    ).run()
    assert not at.exception
    assert any("Open Placeholders" in c.value for c in at.caption)
    assert not any(c.value.startswith("Exports ") for c in at.caption)
    assert any("at most about 15 min" in warning.value for warning in at.warning)


def test_a_bundle_whose_videos_all_failed_is_an_error(browser, request_):
    browser.error = ValueError("The browser closed")
    _, done = bulk_export(request_, _VIDEOS)
    summary = export.summarize_export(done, 100)
    assert summary.level == "error"
    assert summary.message.startswith("No videos were made")


def test_the_bar_moves_with_each_frame(browser, request_):
    seen: list[ExportStatus] = []
    bulk_export(request_, _VIDEOS, status_callback=seen.append)
    fractions = [s.fraction for s in seen if s.fraction is not None]
    assert fractions == sorted(fractions) and fractions[-1] == 1.0
    frames = [s for s in seen if s.detail.startswith("MP4 frame")]
    assert [s.detail for s in frames[:3]] == [f"MP4 frame {n}/3" for n in (1, 2, 3)]
    assert frames[0].part == pytest.approx(1 / 3)
    assert "MP4 frame 1/3" in progress_caption(frames[0])


def test_stop_ends_the_build_between_two_frames(browser, request_):
    with progress.task("bundle", title="Building") as task:

        def stop_at_the_first_frame(status: ExportStatus) -> None:
            if status.detail == "MP4 frame 1/3":
                task.cancel()

        with pytest.raises(progress.Cancelled):
            bulk_export(request_, _VIDEOS, status_callback=stop_at_the_first_frame)
    assert len(browser.draws) == 2


def test_the_api_takes_the_replays_options_for_a_bundle_of_videos(browser, tmp_path):
    words, fixations = sps.load_sample_data()
    options = replace(_VIDEOS, scope=sps.OneTrial(*_TRIAL), screens=("Paragraph",))
    path = sps.export_bundle(
        words,
        fixations,
        tmp_path / "videos.zip",
        options=options,
        playback_speed=2,
        gaze_spotlight=True,
    )
    rows = _videos(path.read_bytes())
    assert list(rows["status"]) == ["written"]
    assert rows["path"].iloc[0].endswith("screen-002-Paragraph/replay.mp4")


@pytest.mark.parametrize(
    ("options", "arguments", "message"),
    [
        (_NO_VIDEOS, {"playback_speed": 2}, "playback_speed changes only"),
        (_NO_VIDEOS, {"trail_length": 5}, "trail_length changes only"),
        ({}, {"playback_speed": 0}, "a number above 0"),
        ({"video_scale": 3}, {}, "video_scale is 0.5 to 2"),
        ({"video_frame_cap": 0}, {}, "video_frame_cap is at least 1"),
        ({"video_frame_cap": 10.5}, {}, "video_frame_cap is a whole number"),
        (
            {"include_mp4": False, "video_scale": 1.0},
            {},
            "video_frame_cap changes only",
        ),
        ({"include_mp4": False}, {}, "video_scale changes only"),
    ],
)
@pytest.mark.parametrize("build", [sps.bundle_code, sps.export_bundle])
def test_what_the_api_refuses(build, options, arguments, message, tmp_path):
    chosen = replace(_VIDEOS, **options)
    frames = (None, None, tmp_path / "x.zip") if build is sps.export_bundle else ()
    with pytest.raises(ValueError, match=message):
        build(*frames, options=chosen, **arguments)


def test_an_option_of_two_scanpaths_is_no_option_of_a_bundle(tmp_path):
    with pytest.raises(TypeError, match="label_b"):
        sps.bundle_code(options=_VIDEOS, label_b="B")


def test_the_code_writes_the_same_videos(browser, tmp_path, monkeypatch):
    """The Python and the command of one bundle of videos build one bundle."""
    code = sps.bundle_code(
        options=replace(
            _VIDEOS, scope=sps.OneTrial(*_TRIAL), screens=("Paragraph",), dpi=300
        ),
        playback_speed=2,
        trail_fixations=True,
        trail_length=5,
        flavor="python",
    )
    assert "include_mp4=True" in code and "playback_speed=2" in code
    monkeypatch.chdir(tmp_path)
    exec(compile(code, "bundle", "exec"), {})  # noqa: S102 — the snippet under test
    from_python = (tmp_path / "scanpath_export.zip").read_bytes()
    browser.draws.clear()  # the command's frames start from the same shade
    command = sps.bundle_code(
        options=replace(_VIDEOS, scope=sps.OneTrial(*_TRIAL), screens=("Paragraph",)),
        playback_speed=2,
        trail_fixations=True,
        trail_length=5,
        flavor="cli",
    )
    import shlex

    argv = shlex.split(command.replace("\\\n", " "))
    for flag in ("--playback-speed", "--trail-fixations", "--frame-cap"):
        assert flag in argv
    cli.main(argv[1:])
    from_cli = (tmp_path / "scanpath_export.zip").read_bytes()

    def members(data: bytes) -> dict[str, bytes]:
        with zipfile.ZipFile(io.BytesIO(data)) as bundle:
            return {
                n: bundle.read(n)
                for n in bundle.namelist()
                if n.endswith((".mp4", "plot_config.json"))
            }

    assert members(from_python) == members(from_cli)


def test_a_command_without_videos_leaves_the_replays_flags_out():
    code = sps.bundle_code(flavor="both")
    assert "playback" not in code and "video" not in code and "trail" not in code


def test_the_panel_offers_videos(monkeypatch):
    """The size and the cap wait for a format; picked, the plan and the code
    count the videos with the plot's own playback settings."""
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
    at.run()
    at.session_state["ui_mode"] = "full"
    at.session_state["bulk_export_code"] = True
    at.session_state["single_playback_speed"] = 2.0
    at.session_state["global_trail_fixations"] = True
    at.run()
    assert not at.exception, at.exception
    size = editor_key(at, "bulk_export_video_scale")
    cap = editor_key(at, "bulk_export_video_cap")
    assert at.select_slider(key=size).disabled and at.checkbox(key=cap).disabled
    assert "playback_speed" not in at.session_state["_bundle_code_current"].python
    at.pills(key=editor_key(at, "bulk_export_videofmts")).set_value(["MP4"])
    at.multiselect(key=editor_key(at, "bulk_export_screens")).set_value(["Title"])
    at.run()
    assert not at.exception, at.exception
    size = editor_key(at, "bulk_export_video_scale")
    assert not at.select_slider(key=size).disabled
    captions = [note.value for note in at.caption]
    assert any(
        "6 figure files and 6 videos. The videos can take" in c for c in captions
    )
    assert any("play at ×2" in c for c in captions)
    code = at.session_state["_bundle_code_current"]
    for part in ("include_mp4=True", "video_frame_cap=250", "trail_fixations=True"):
        assert part in code.python
    assert "playback_speed=2.0" in code.python
    assert "--playback-speed" in code.cli and not code.cli_unsupported
