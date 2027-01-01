"""Tests for rasterizing the scanpath animation to GIF / MP4.

The heavy Kaleido (headless-Chrome) rendering is exercised by a single
end-to-end test that *skips* when no browser is available (mirroring how the
bulk-export tests avoid Kaleido). Everything else — frame selection, the static
snapshot, the elapsed labels, both encoders and the duration-preservation
math — is tested without a browser, using PNG frames synthesized with Pillow.
"""

from __future__ import annotations

import io
import os
import tempfile

import imageio.v3 as iio
import numpy as np
import plotly.graph_objects as go
import pytest
from PIL import Image

from scanpath_studio.figures import animation_export as ae
from scanpath_studio.figures.animation_export import (
    AnimationExportError,
    encode_gif,
    encode_mp4,
    export_animation,
    mime_for,
)
from scanpath_studio.figures.file_citation import stamp
from scanpath_studio.figures.plots import (
    animation_timeline_summary,
    make_scanpath_animation,
)

_MP4_DT_MS = 1000.0 / 60.0  # the module's fixed MP4 timebase


def _png(color, size=(48, 32)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _solid_frames(n: int) -> list[bytes]:
    # Distinct colours so the encoders see genuinely different frames.
    return [_png((10 * i % 256, 20 * i % 256, 30 * i % 256)) for i in range(n)]


def _mp4_frame_count(data: bytes) -> int:
    # `mkstemp`, not `mktemp`: the latter only reserves a *name* and leaves a
    # window in which anything else can create that path first, which is why it
    # is deprecated. `mkstemp` creates the file atomically, 0600, and hands back
    # an already-open descriptor.
    fd, path = tempfile.mkstemp(suffix=".mp4")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        return sum(1 for _ in iio.imiter(path))
    finally:
        os.unlink(path)


@pytest.fixture
def anim_fig(normalized_words_df, normalized_fixations_df):
    return make_scanpath_animation(
        normalized_words_df,
        normalized_fixations_df,
        canvas_width=800,
        canvas_height=600,
        base_font_size=12,
        font_family="Arial",
        playback_speed=1.0,
        show_word_boxes=True,
        show_text=True,
        show_saccades=True,
        show_fixation_index=True,
        marker_size_range=(8, 24),
        fixation_index_font_size=10,
        fixation_index_font_color="#000000",
    )


class TestMimeFor:
    def test_known_formats(self):
        assert mime_for("gif") == "image/gif"
        assert mime_for("mp4") == "video/mp4"
        assert mime_for("MP4") == "video/mp4"


class TestSelectFrames:
    def test_no_cap_returns_all(self):
        assert ae._select_frames(10, None) == list(range(10))

    def test_cap_above_count_returns_all(self):
        assert ae._select_frames(5, 100) == list(range(5))

    def test_cap_downsamples_and_keeps_endpoints(self):
        idx = ae._select_frames(100, 10)
        assert len(idx) <= 10
        assert idx[0] == 0
        assert idx[-1] == 99
        assert idx == sorted(set(idx))  # sorted & de-duplicated

    def test_nonpositive_cap_returns_all(self):
        assert ae._select_frames(7, 0) == list(range(7))


class TestStaticBase:
    def test_strips_controls_and_frames(self, anim_fig):
        assert anim_fig.layout.updatemenus  # precondition: the live fig has controls
        assert anim_fig.layout.sliders
        base = ae._static_base(anim_fig)
        assert tuple(base.layout.updatemenus) == ()
        assert tuple(base.layout.sliders) == ()
        assert tuple(base.frames) == ()
        # Top margin trimmed to the slim static band, height reduced to match.
        assert base.layout.margin.t == ae._STATIC_TOP_MARGIN_PX
        assert base.layout.margin.l == anim_fig.layout.margin.l
        assert int(base.layout.height) < int(anim_fig.layout.height)
        # The replay's clock is for the live player, not every raster.
        assert base.layout.meta is None

    def test_export_skips_copying_the_raw_sample_history(self):
        class Samples(list[int]):
            def __deepcopy__(self, memo):
                raise AssertionError("Copying the replay's sample history")

        fig = go.Figure(layout={"meta": {"sample_times": []}})
        fig.layout.meta["sample_times"] = Samples([0, 1, 2])
        assert ae._static_base(fig).layout.meta is None

    def test_does_not_mutate_original(self, anim_fig):
        n_frames = len(anim_fig.frames)
        ae._static_base(anim_fig)
        # The tab reuses the same fig for the interactive HTML export, so the
        # snapshot must be a copy — the controls and frames must survive.
        assert len(anim_fig.frames) == n_frames
        assert len(anim_fig.layout.updatemenus) == 1
        assert len(anim_fig.layout.sliders) == 1
        assert anim_fig.layout.meta["scanpath_frame_times_ms"]


class TestElapsedLabels:
    def test_labels_match_slider_steps(self, anim_fig):
        labels = ae._elapsed_labels(anim_fig, len(anim_fig.frames))
        assert len(labels) == len(anim_fig.frames)
        assert all(lbl.endswith("s") for lbl in labels)

    def test_no_slider_returns_blanks(self):
        fig = go.Figure()
        assert ae._elapsed_labels(fig, 3) == ["", "", ""]


def _annotation_record(annotation) -> dict:
    keep = ("name", "text", "x", "y", "xanchor", "yanchor", "yshift")
    return {k: v for k, v in annotation.to_plotly_json().items() if k in keep}


def _frames_sent_to_kaleido(monkeypatch, fig, **kwargs) -> list:
    """Run the real raster loop; return the layouts handed to Kaleido."""
    import kaleido

    sent = []

    def _capture(figure, **_opts):
        sent.append(go.Figure(figure).layout)
        return _png("white")

    monkeypatch.setattr(ae, "chromium_browser_path", lambda: "unused-browser")
    monkeypatch.setattr(kaleido, "start_sync_server", lambda **_k: None)
    monkeypatch.setattr(kaleido, "stop_sync_server", lambda **_k: None)
    monkeypatch.setattr(kaleido, "calc_fig_sync", _capture)
    ae.render_png_frames(fig, frame_indices=[0, len(fig.frames) - 1], **kwargs)
    return sent


class TestRasterFrameAnnotations:
    """The clip keeps the figure's own annotations; the readout is one more."""

    @pytest.fixture
    def finished_fig(self, normalized_words_df, normalized_fixations_df):
        from scanpath_studio.figures.export import annotate_figure
        from scanpath_studio.figures.plots import add_illustration_label

        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            show_duration_size_legend=True,
        )
        # What the app's finishing step adds before handing the figure over.
        add_illustration_label(fig, ["Playback speed changed"])
        annotate_figure(fig, title="A title", caption="A caption")
        return fig

    def test_first_and_last_frames_keep_every_annotation(
        self, monkeypatch, finished_fig
    ):
        before = [_annotation_record(a) for a in finished_fig.layout.annotations]
        assert any("Illustration" in a["text"] for a in before)  # precondition
        assert any(a["text"] == "A caption" for a in before)
        assert any(a.get("name") == "duration_size_key" for a in before)
        labels = ae._elapsed_labels(finished_fig, len(finished_fig.frames))
        sent = _frames_sent_to_kaleido(monkeypatch, finished_fig)
        assert len(sent) == 2
        for layout, label in zip(sent, (labels[0], labels[-1])):
            records = [_annotation_record(a) for a in layout.annotations]
            elapsed = [a for a in records if a.get("name") == "elapsed_readout"]
            assert [a["text"] for a in elapsed] == [f"Elapsed: {label}"]
            assert [a for a in records if a.get("name") != "elapsed_readout"] == (
                before
            )
            assert sum(a["text"].startswith("Elapsed") for a in records) == 1
        # The caller's figure is untouched — the HTML export reuses it.
        assert [
            _annotation_record(a) for a in finished_fig.layout.annotations
        ] == before

    def test_no_readout_when_elapsed_is_off(self, monkeypatch, finished_fig):
        before = [_annotation_record(a) for a in finished_fig.layout.annotations]
        sent = _frames_sent_to_kaleido(monkeypatch, finished_fig, show_elapsed=False)
        for layout in sent:
            assert [_annotation_record(a) for a in layout.annotations] == before

    def test_only_the_control_band_is_trimmed(self, monkeypatch, finished_fig):
        # A title above, a caption below and the grid / colour-bar reserves at
        # the sides keep their margins; only the transport band goes.
        from scanpath_studio.figures.plots import CONTROLS_MARGIN_PX

        margin = finished_fig.layout.margin
        trim = CONTROLS_MARGIN_PX - ae._STATIC_TOP_MARGIN_PX
        layout = _frames_sent_to_kaleido(monkeypatch, finished_fig)[0]
        assert layout.margin.t == margin.t - trim
        assert (layout.margin.l, layout.margin.r, layout.margin.b) == (
            margin.l,
            margin.r,
            margin.b,
        )
        assert layout.height == finished_fig.layout.height - trim
        assert ae._static_height(finished_fig) == layout.height


class TestEncodeGif:
    def test_produces_valid_multiframe_gif(self):
        frames = _solid_frames(4)
        data = encode_gif(frames, 100.0)
        assert data[:6] == b"GIF89a"
        img = Image.open(io.BytesIO(data))
        assert getattr(img, "n_frames", 1) == 4

    def test_empty_raises(self):
        with pytest.raises(AnimationExportError):
            encode_gif([], 100.0)

    def test_streams_instead_of_decoding_every_frame_up_front(self):
        # Decoding the whole clip into a list of RGB images before writing one
        # byte would cost ~10 MB a frame at 2×, ~4.6 GB for a capped hosted
        # export. Count the live decoded images while the encoder pulls frames:
        # streaming keeps a constant handful, not one per frame.
        import gc

        def live_images() -> int:
            return sum(isinstance(o, Image.Image) for o in gc.get_objects())

        baseline = live_images()
        seen: list[int] = []

        def frames():
            for png in _solid_frames(24):
                seen.append(live_images() - baseline)
                yield png

        encode_gif(frames(), 50.0)
        assert max(seen) <= 4, seen

    def test_bytes_match_pillows_own_multiframe_writer(self):
        # Streaming must not change the file: same header, palettes, delays and
        # loop as `save(save_all=True)`, including folding a run of identical
        # frames into one longer frame.
        frames = _solid_frames(5)
        frames = frames[:3] + [frames[2], frames[2]] + frames[3:]
        imgs = [Image.open(io.BytesIO(b)).convert("RGB") for b in frames]
        reference = io.BytesIO()
        imgs[0].save(
            reference,
            format="GIF",
            save_all=True,
            append_images=imgs[1:],
            duration=100,
            loop=0,
            disposal=2,
            optimize=True,
        )
        data = encode_gif(frames, 100.0)
        # Plus the citation's comment extension (`file_citation`).
        assert data == stamp(reference.getvalue(), "gif")
        img = Image.open(io.BytesIO(data))
        assert img.n_frames == 5
        durations = []
        for i in range(img.n_frames):
            img.seek(i)
            durations.append(img.info["duration"])
        assert durations == [100, 100, 300, 100, 100]

    @pytest.mark.parametrize("frame_ms", [26.667, 37.5, 97.6, 136.1])
    def test_delays_add_up_to_the_clip(self, frame_ms):
        # GIF stores whole centiseconds and Pillow truncates the rest, so a
        # 26.7 ms frame would be written as 20 ms and the clip would run 25 %
        # fast. Each delay is rounded against the running total instead.
        data = encode_gif(_solid_frames(30), frame_ms)
        img = Image.open(io.BytesIO(data))
        delays = []
        for i in range(img.n_frames):
            img.seek(i)
            delays.append(img.info["duration"])
        assert sum(delays) == pytest.approx(30 * frame_ms, abs=10)
        assert min(delays) >= 20


class TestGifPixelBudget:
    """A GIF too large for this server is refused up front."""

    def test_under_budget_passes(self):
        ae.check_gif_budget(250, 960, 524, 2.0, budget=ae.GIF_PIXEL_BUDGET_HOSTED)

    def test_over_budget_names_the_ways_back(self):
        with pytest.raises(ae.AnimationBudgetError) as err:
            ae.check_gif_budget(2000, 960, 524, 2.0, budget=ae.GIF_PIXEL_BUDGET_HOSTED)
        message = str(err.value)
        assert "MP4" in message
        # 800 Mpx / (1920 × 1048 px) — the frame count that would fit at 2×.
        assert "397 frames" in message
        assert isinstance(err.value, AnimationExportError)

    def test_hosted_servers_get_the_lower_budget(self, monkeypatch):
        n, w, h, scale = 1000, 960, 600, 2.0  # 2.3 Gpx: fine locally, not shared
        monkeypatch.setattr(ae, "served_to_other_machines", lambda: False)
        ae.check_gif_budget(n, w, h, scale)
        monkeypatch.setattr(ae, "served_to_other_machines", lambda: True)
        with pytest.raises(ae.AnimationBudgetError, match="shared server"):
            ae.check_gif_budget(n, w, h, scale)

    def test_a_script_is_not_a_shared_server(self):
        # No Streamlit runtime → the caller's own machine, whatever the options.
        assert ae.served_to_other_machines() is False

    def test_export_refuses_before_rendering(self, monkeypatch, anim_fig):
        monkeypatch.setattr(ae, "served_to_other_machines", lambda: True)
        monkeypatch.setattr(ae, "GIF_PIXEL_BUDGET_HOSTED", 1)

        def must_not_render(*args, **kwargs):
            pytest.fail("an over-budget GIF must be refused before Kaleido starts")

        monkeypatch.setattr(ae, "render_png_frames", must_not_render)
        with pytest.raises(ae.AnimationBudgetError):
            export_animation(anim_fig, fmt="gif", frame_duration_ms=40.0)

    def test_mp4_is_not_budgeted(self, monkeypatch, anim_fig):
        monkeypatch.setattr(ae, "served_to_other_machines", lambda: True)
        monkeypatch.setattr(ae, "GIF_PIXEL_BUDGET_HOSTED", 1)
        monkeypatch.setattr(
            ae,
            "_iter_png_frames",
            lambda fig, **kw: (_png((1, 2, 3)) for _ in kw["frame_indices"]),
        )
        monkeypatch.setattr(ae, "encode_mp4", lambda pngs, dur: b"ftyp-stub")
        assert export_animation(anim_fig, fmt="mp4", frame_duration_ms=40.0)


class TestEncodeMp4:
    def test_encoder_pulls_one_at_a_time_and_releases_the_browser_on_failure(
        self, monkeypatch, anim_fig
    ):
        events = []

        def render(*a, **kw):
            try:
                for i in kw["frame_indices"]:
                    events.append(i)
                    yield b"frame"
            finally:
                events.append("closed")

        def fail(pngs, dur):
            assert events == []
            assert next(pngs) == b"frame"
            assert events == [0]
            raise AnimationExportError("encoder stopped")

        monkeypatch.setattr(ae, "_iter_png_frames", render)
        monkeypatch.setattr(ae, "encode_mp4", fail)
        with pytest.raises(AnimationExportError, match="encoder stopped"):
            export_animation(anim_fig, fmt="mp4", frame_duration_ms=40)
        assert events == [0, "closed"]

    def test_stream_and_list_encode_identically(self):
        frames = _solid_frames(4)
        assert encode_mp4(iter(frames), 41.5) == encode_mp4(frames, 41.5)

    def test_produces_valid_mp4(self):
        data = encode_mp4(_solid_frames(3), 100.0)
        assert b"ftyp" in data[:64]
        assert len(data) > 0

    def test_frame_count_tracks_duration_exactly(self):
        # 60 fps timebase + error diffusion => round(n * dur / dt) video frames.
        n, dur = 4, 250.0
        data = encode_mp4(_solid_frames(n), dur)
        assert _mp4_frame_count(data) == round(n * dur / _MP4_DT_MS)

    def test_odd_dimensions_are_padded(self):
        # 47x31 is odd on both axes; yuv420p requires even dims, so the encoder
        # must pad rather than crash.
        odd = [_png((200, 0, 0), size=(47, 31)), _png((0, 200, 0), size=(47, 31))]
        data = encode_mp4(odd, 100.0)
        assert b"ftyp" in data[:64]

    def test_empty_raises(self):
        with pytest.raises(AnimationExportError):
            encode_mp4([], 100.0)


class TestExportAnimationValidation:
    def test_unknown_format_raises_valueerror(self, anim_fig):
        with pytest.raises(ValueError, match="Unsupported format 'webm'"):
            export_animation(anim_fig, fmt="webm", frame_duration_ms=50.0)

    def test_no_frames_raises_export_error(self):
        with pytest.raises(AnimationExportError):
            export_animation(go.Figure(), fmt="mp4", frame_duration_ms=50.0)


def test_the_missing_browser_hint_works_in_the_desktop_app_too():
    """The hint offers no `kaleido_get_chrome`, `plotly_get_chrome` or Python
    one-liner — none of which exists in the frozen desktop bundle. What both
    installs can do is install a browser `chromium_browser_path` finds; the one
    command it gives is labelled as the pip install's."""
    hint = ae.CHROME_INSTALL_HINT
    for browser in ("Chrome", "Chromium", "Edge"):
        assert browser in hint
    assert "kaleido_get_chrome" not in hint
    assert "get_chrome_sync" not in hint
    assert "pip install" in hint


class TestDownsampleDurationPreserved:
    """Downsampling renders fewer frames but holds each longer, so total runtime
    is unchanged. This tests the orchestration math with the renderer stubbed."""

    def test_runtime_preserved_when_capped(self, monkeypatch, anim_fig):
        captured = {}

        def fake_render(
            fig,
            *,
            scale,
            show_elapsed,
            frame_indices,
            reading_times=None,
            draw=None,
            progress_callback=None,
        ):
            return [_png((0, 0, 0))] * len(frame_indices), (48, 32)

        def fake_gif(pngs, duration_ms, **kwargs):
            captured["n"] = len(pngs)
            captured["dur"] = duration_ms
            return b"GIF89a-stub"

        monkeypatch.setattr(ae, "render_png_frames", fake_render)
        monkeypatch.setattr(ae, "encode_gif", fake_gif)

        n = len(anim_fig.frames)
        assert n >= 2
        cap = max(2, n // 2)
        export_animation(anim_fig, fmt="gif", frame_duration_ms=40.0, max_frames=cap)

        assert captured["n"] <= cap
        # n_selected * scaled_duration == original n * original duration
        assert captured["n"] * captured["dur"] == pytest.approx(n * 40.0)

    def test_no_cap_keeps_duration(self, monkeypatch, anim_fig):
        captured = {}

        def fake_render(
            fig,
            *,
            scale,
            show_elapsed,
            frame_indices,
            reading_times=None,
            draw=None,
            progress_callback=None,
        ):
            yield from (_png((1, 2, 3)) for _ in frame_indices)

        monkeypatch.setattr(ae, "_iter_png_frames", fake_render)
        monkeypatch.setattr(
            ae,
            "encode_mp4",
            lambda pngs, dur: (
                captured.update(n=len(list(pngs)), dur=dur) or b"ftyp-stub"
            ),
        )

        n = len(anim_fig.frames)
        export_animation(anim_fig, fmt="mp4", frame_duration_ms=33.0)
        assert captured["n"] == n
        assert captured["dur"] == pytest.approx(33.0)


class TestRealTimeClip:
    """A clip lasts what the on-screen replay lasts — the reading span
    over the speed — however fast that replay is."""

    def _capture(self, monkeypatch, fmt):
        captured = {}

        def fake_render(
            fig,
            *,
            scale,
            show_elapsed,
            frame_indices,
            reading_times=None,
            draw=None,
            progress_callback=None,
        ):
            captured["indices"] = list(frame_indices)
            return [_png((0, 0, 0))] * len(frame_indices), (48, 32)

        def fake_encode(pngs, duration_ms, **kwargs):
            captured["n"] = len(list(pngs))
            captured["dur"] = duration_ms
            return b"stub"

        monkeypatch.setattr(ae, "render_png_frames", fake_render)

        def stream(*args, **kwargs):
            yield from fake_render(*args, **kwargs)[0]

        monkeypatch.setattr(ae, "_iter_png_frames", stream)
        monkeypatch.setattr(ae, f"encode_{fmt}", fake_encode)
        return captured

    @pytest.mark.parametrize("fmt", ["gif", "mp4"])
    def test_the_frame_time_defaults_to_the_replays_own(
        self, monkeypatch, anim_fig, normalized_fixations_df, fmt
    ):
        captured = self._capture(monkeypatch, fmt)
        export_animation(anim_fig, fmt=fmt)
        summary = animation_timeline_summary([normalized_fixations_df], 1.0)
        playback_ms = summary["playback_ms"]
        assert captured["n"] == len(anim_fig.frames)
        assert captured["n"] * captured["dur"] == pytest.approx(playback_ms)

    def test_a_figure_without_a_replay_clock_needs_a_frame_time(self, anim_fig):
        bare = go.Figure(anim_fig)
        bare.layout.meta = None
        with pytest.raises(ValueError, match="frame_duration_ms"):
            export_animation(bare, fmt="mp4")

    @pytest.mark.parametrize(("fmt", "shortest_ms"), [("mp4", _MP4_DT_MS), ("gif", 20)])
    def test_a_replay_faster_than_the_format_drops_frames(
        self, monkeypatch, anim_fig, fmt, shortest_ms
    ):
        # A 5 ms frame is shorter than one 60 fps video frame, and than the
        # shortest delay GIF viewers honour. Holding every frame that long would
        # stretch the clip; dropping frames keeps it on time — what the player
        # does between display ticks.
        captured = self._capture(monkeypatch, fmt)
        n = len(anim_fig.frames)
        export_animation(anim_fig, fmt=fmt, frame_duration_ms=5.0)
        assert captured["n"] < n
        assert captured["dur"] >= shortest_ms - 1e-9
        assert captured["n"] * captured["dur"] == pytest.approx(n * 5.0)
        assert captured["indices"][0] == 0
        # At each actual display boundary the chosen state has already occurred,
        # except the last image, which ends with the replay and shows all of it.
        times = anim_fig.layout.meta["scanpath_frame_times_ms"]
        tick = 10 if fmt == "gif" else _MP4_DT_MS
        *held, last = captured["indices"]
        for i, frame in enumerate(held):
            boundary = round(i * captured["dur"] / tick) * tick
            reading_time = boundary * times[-1] / (n * 5)
            assert times[frame] <= reading_time
            if frame + 1 < n:
                assert times[frame + 1] > reading_time
        assert last == n - 1

    @pytest.mark.parametrize("fmt", ["gif", "mp4"])
    @pytest.mark.parametrize("max_frames", [None, 2, 7, 40])
    def test_the_clip_ends_on_the_complete_scanpath(
        self, monkeypatch, anim_fig, fmt, max_frames
    ):
        captured = self._capture(monkeypatch, fmt)
        export_animation(anim_fig, fmt=fmt, max_frames=max_frames)
        assert captured["indices"][0] == 0
        assert captured["indices"][-1] == len(anim_fig.frames) - 1

    def test_every_screen_of_a_demo_text_ends_with_its_last_fixation(self, monkeypatch):
        from scanpath_studio import api
        from tests.conftest import demo_text_slice

        # Both readers' readings of one text: recorded clocks, five screens
        # each, from 3 fixations to 117. The rule for the last image is
        # checked above on a synthetic replay at several frame caps; this
        # checks it on real replays, as the API builds them per screen.
        words, fixations = demo_text_slice(*api.load_sample_data(names="canonical"))
        captured = self._capture(monkeypatch, "mp4")
        # Each screen of a multi-screen reading is its own replay, timed from
        # that screen's first fixation.
        for (pid, tid, screen), part in fixations.groupby(
            ["participant_id", "trial_id", "screen_id"]
        ):
            fig = api.animate_scanpath(words, fixations, pid, tid, screen=screen)
            export_animation(fig, fmt="mp4")
            times = fig.layout.meta["scanpath_frame_times_ms"]
            onsets = part["timestamp_ms"].sort_values().to_numpy()
            onsets = onsets - onsets[0]
            shown_at_end = np.searchsorted(
                onsets, times[captured["indices"][-1]], side="right"
            )
            assert shown_at_end == len(onsets), (pid, tid, screen)


class TestEndToEnd:
    """Real Kaleido render — skipped when no Chrome/Chromium is available."""

    def _export(self, fig, fmt, **kw):
        try:
            return export_animation(
                fig, fmt=fmt, frame_duration_ms=60.0, scale=0.5, **kw
            )
        except AnimationExportError as exc:
            pytest.skip(f"Kaleido/Chrome unavailable: {exc}")

    def test_mp4_end_to_end(self, anim_fig):
        data = self._export(anim_fig, "mp4")
        assert b"ftyp" in data[:64]
        count = _mp4_frame_count(data)
        assert count >= len(anim_fig.frames)

    def test_gif_end_to_end(self, anim_fig):
        data = self._export(anim_fig, "gif")
        assert data[:6] in (b"GIF87a", b"GIF89a")
        img = Image.open(io.BytesIO(data))
        # PIL coalesces identical consecutive frames (the uniform time grid
        # yields identical frames during the final dwell) — runtime is preserved by
        # summing their durations, so the GIF frame count is ≤ the figure's.
        assert 1 <= getattr(img, "n_frames", 1) <= len(anim_fig.frames)

    def test_runtime_matches_quoted_playback(
        self, normalized_words_df, normalized_fixations_df
    ):
        # The clip's runtime must equal the playback time the tab quotes, so it
        # must be exported with that same per-frame duration (not the helper's).
        speed = 1.0
        fig = make_scanpath_animation(
            normalized_words_df,
            normalized_fixations_df,
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            playback_speed=speed,
        )
        n = len(fig.frames)
        summary = animation_timeline_summary([normalized_fixations_df], speed)
        playback_ms = summary["playback_ms"]
        frame_ms = playback_ms / n
        try:
            data = export_animation(
                fig, fmt="mp4", frame_duration_ms=frame_ms, scale=0.5
            )
        except AnimationExportError as exc:
            pytest.skip(f"Kaleido/Chrome unavailable: {exc}")
        # 60 fps timebase + error diffusion => round(total playback / dt) frames.
        expected_video_frames = round(n * frame_ms / _MP4_DT_MS)
        count = _mp4_frame_count(data)
        assert count == expected_video_frames


@pytest.mark.skipif(
    not os.path.exists("/usr/bin/false"), reason="needs a browser that exits at once"
)
# Kaleido's server thread dies with the browser, which is the point.
@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_browser_that_closes_at_once_fails_the_render_instead_of_hanging():
    """When Kaleido's warm server thread dies with the browser, the render fails
    rather than ``calc_fig_sync`` waiting for it forever (a hung "Render GIF"
    in the frozen desktop app)."""
    import kaleido

    fig = go.Figure(go.Scatter(x=[1], y=[1]))
    with ae.KALEIDO_LOCK:
        kaleido.start_sync_server(path="/usr/bin/false", silence_warnings=True)
        try:
            with pytest.raises(ae.RendererStoppedError):
                ae.warm_calc_fig(fig, {"format": "png"})
        finally:
            kaleido.stop_sync_server(silence_warnings=True)


def test_dense_history_draws_only_requested_movie_frames(monkeypatch):
    """The rasterizer draws every reached sample at each selected time."""
    import kaleido
    import pandas as pd

    from scanpath_studio import api
    from scanpath_studio.figures import replay_frames

    count = 20001
    gaze = pd.DataFrame(
        dict(
            participant_id="reader",
            trial_id="one",
            x=12,
            y=10,
            timestamp_ms=range(count),
        )
    )
    fig = api.animate_scanpath(raw_gaze=gaze, gaze_history="all", anim_grid_step_ms=100)
    assert fig.layout.meta[replay_frames.COMPACT] and len(fig.frames) == 1
    n_frames = len(fig.layout.meta["scanpath_frame_times_ms"])
    calls = []
    rasterized = []
    at_time = replay_frames.at_time

    def draw(terminal, readings, ms, name):
        calls.append(ms)
        return at_time(terminal, readings, ms, name)

    def raster(frame, options):
        rasterized.append(len(frame.data[0].x))
        return _png("white")

    monkeypatch.setattr(replay_frames, "at_time", draw)
    monkeypatch.setattr(ae, "chromium_browser_path", lambda: "unused-browser")
    monkeypatch.setattr(kaleido, "start_sync_server", lambda **kw: None)
    monkeypatch.setattr(kaleido, "stop_sync_server", lambda **kw: None)
    monkeypatch.setattr(ae, "warm_calc_fig", raster)
    ae.render_png_frames(fig, frame_indices=[0, n_frames - 1])
    assert calls == [0, count - 1]
    assert rasterized == [1, count]


@pytest.mark.parametrize("fmt", ["gif", "mp4"])
@pytest.mark.parametrize("compact", [True, False])
@pytest.mark.parametrize("words_only", [True, False])
def test_movie_samples_the_word_at_output_time(monkeypatch, fmt, compact, words_only):
    import kaleido

    from scanpath_studio.dataio import synthetic
    from scanpath_studio.figures import plots

    words, fixations = synthetic.load_synthetic_data()
    fig, _ = plots.build_scanpath_replay(
        words,
        fixations.iloc[:3].assign(
            timestamp_ms=[0, 145, 300],
            duration_ms=[80, 30, 260],
            word_id=[None, 1, None],
        ),
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
        compact=compact,
        anim_grid_step_ms=100,
        highlight_current_word=True,
        show_fixations=not words_only,
        show_saccades=False,
        fade_fixations=True,
    )
    # The entire 145–175 ms fixation is between slider ticks, but both
    # encoders display an image during it. The next image must clear it.
    drawn = []

    def capture(frame, options):
        outline = next(t for t in frame.data if t.name == "Current word")
        drawn.append((outline.x[0], frame.layout.annotations[-1].text))
        return _png("white")

    monkeypatch.setattr(ae, "chromium_browser_path", lambda: "unused-browser")
    monkeypatch.setattr(kaleido, "start_sync_server", lambda **kw: None)
    monkeypatch.setattr(kaleido, "stop_sync_server", lambda **kw: None)
    monkeypatch.setattr(ae, "warm_calc_fig", capture)
    monkeypatch.setattr(ae, f"encode_{fmt}", lambda frames, ms: b"".join(frames))
    export_animation(fig, fmt=fmt)
    assert [x for x, _ in drawn] == [None, None, 200, None, None, None, None]
    assert ("0.160" if fmt == "gif" else "0.167") in drawn[2][1]
    if words_only:
        with pytest.raises(AnimationExportError, match="HTML replay"):
            export_animation(fig, fmt=fmt, max_frames=2)


@pytest.mark.parametrize("fmt", ["gif", "mp4"])
@pytest.mark.parametrize("dots", [False, True])
def test_final_movie_interval_still_belongs_to_the_last_fixation(fmt, dots):
    from scanpath_studio.dataio import synthetic
    from scanpath_studio.figures import plots

    words, fixations = synthetic.load_synthetic_data()
    fig, _ = plots.build_scanpath_replay(
        words,
        fixations.iloc[:2].assign(
            timestamp_ms=[0, 500], duration_ms=[400, 100], word_id=[None, 1]
        ),
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
        anim_grid_step_ms=100,
        highlight_current_word=True,
        show_fixations=dots,
        show_saccades=False,
    )
    indices, _, times = ae._clip_grid(
        fig, fmt, plots.animation_clip_frame_ms(fig), None
    )
    assert 500 <= times[-1] < 600
    updates = [dict(frame) for _, frame in ae._frame_updates(fig, indices, times)]
    slot = next(i for i, t in enumerate(fig.data) if t.name == "Current word")
    assert updates[-1][slot]["x"][0] == 200


def test_native_movie_frames_accept_arbitrary_plotly_metadata():
    fig = go.Figure(layout={"meta": ["experiment"]}, frames=[go.Frame(name="0")])
    assert ae._frame_count(fig) == 1
    assert [(i, list(updates)) for i, updates in ae._frame_updates(fig, [0])] == [
        (0, [])
    ]
