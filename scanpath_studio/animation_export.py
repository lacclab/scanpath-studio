"""Render a Plotly scanpath animation to a shareable GIF or MP4 clip.

The **Animate** toggle (in the Scanpath Visualization control rail) builds a Plotly
``go.Figure`` with one frame per fixation onset (see
:func:`scanpath_studio.plots.make_scanpath_animation`). The
interactive **HTML** export keeps that figure verbatim — play button, slider and
all. This module is the non-interactive counterpart: it rasterizes the very same
frames and encodes them into a GIF or MP4 you can drop into a slide deck, a paper,
or a chat without needing a browser to replay it.

How it stays faithful to what the user sees on screen:

* **Same frames.** Each ``go.Frame`` is applied onto a frameless copy of the base
  figure and rendered to PNG, so word boxes, true-to-scale labels, saccades,
  order numbers and the orange current-fixation highlight all match the live view.
* **Same clock.** The on-screen replay takes ``reading span / playback speed``
  (the wall-clock player); the clip spreads that over its frames, so its
  runtime equals the playback time quoted on screen
  (``animation_timeline_summary``'s ``playback_ms``).
  A replay faster than the format can show drops frames to stay on time, as the
  player does between display ticks (:func:`clip_frame_count`).
* **Same readout.** The slider's "Elapsed: X.Xs" value is re-drawn as a static
  annotation per frame, since the interactive slider can't survive rasterization.

Rendering goes through Kaleido (headless Chrome), the same engine the PNG/SVG/PDF
exports use. A *single* browser is kept warm across all frames
(``start_sync_server`` → ``calc_fig_sync`` → ``stop_sync_server``): the per-call
``fig.to_image`` cold-starts Chrome every time (~10 s/frame), whereas a warm
browser renders each frame in a fraction of a second.
"""

from __future__ import annotations

import io
import os
import queue
import shutil
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from time import perf_counter
from typing import Any

import numpy as np
import plotly.graph_objects as go

from . import replay_frames
from .export_status import ExportStage, StatusCallback, emit_status
from .file_citation import mp4_metadata_args, stamp

# The interactive formats live elsewhere; these are the rasterized clip formats.
VIDEO_FORMATS: tuple[str, ...] = ("gif", "mp4")
#: Optional limit for a quicker clip export. The replay keeps its duration.
EXPORT_FRAME_CAP = 250

# A GIF's cost grows with its raster pixels — every frame is decoded,
# palette-quantized and written whole (``disposal=2`` stores full frames, not
# deltas), and the finished file is held in memory for the download. The encoder
# streams, so a frame does not cost its decoded size for the whole encode, but the
# rendered PNGs and the output still scale with
# frames × width × height × scale². So a GIF over this budget is refused before
# Kaleido starts. A server other machines can reach gets the lower figure: it is
# shared, and one visitor's 2000-frame, 2× clip is everyone's outage. Locally the
# budget only catches the absurd — the rail's own ceiling (2000 frames at 2× of a
# display-capped figure, ~6 Gpx) fits under it. MP4 is not budgeted: its frames go
# straight through ffmpeg and H.264 keeps the file small, which is also why the
# refusal points at it.
GIF_PIXEL_BUDGET_LOCAL = 8_000_000_000
GIF_PIXEL_BUDGET_HOSTED = 800_000_000

_MIME = {"gif": "image/gif", "mp4": "video/mp4"}

# make_scanpath_animation reserves `plots._CONTROLS_MARGIN_PX` of top margin for
# the play/slider controls. With the controls stripped we reclaim that band down
# to a slim one that still fits the "Elapsed" annotation. Only that band goes: a
# title above it, a caption or horizontal colour bar below the plot, a vertical
# colour bar on the right and the coordinate-grid ticks keep their own margins.
_STATIC_TOP_MARGIN_PX = 28
# The one annotation the raster loop owns — found by name so a frame updates its
# text and nothing else (the figure's captions, keys and disclosures stay).
_ELAPSED_ANNOTATION_NAME = "elapsed_readout"

# Floor on a GIF frame delay: the format stores delays in centiseconds and many
# viewers silently promote sub-20 ms delays to ~100 ms, so clamp here to keep
# fast playback honest. MP4 has no such quirk. A replay whose frames are shorter
# than this renders fewer of them instead (`clip_frame_count`).
_GIF_MIN_FRAME_MS = 20
# MP4 plays at one constant rate, but animation frames last anything from a few
# ms (fast playback on a fine grid) to several hundred (×0.25, or a downsampled
# long trial). We encode at a fixed, universally-playable rate and hold each
# animation frame for the right number of video frames (repeats compress to
# ~nothing in H.264); frames shorter than one video frame are dropped first
# (`clip_frame_count`), so the clip's runtime tracks the replay across the range.
_MP4_FPS = 60.0

ProgressCallback = Callable[[int, int], None]

# Kaleido's warm server (`start_sync_server` → `calc_fig_sync` → `stop_sync_server`)
# is one process-wide singleton whose task and result queues are unlocked: two
# renders overlapping on it can each collect the other's bytes, and one's stop can
# strand the other. Every warm-server span in the app holds this lock for its whole
# start → render → stop, so overlapping exports queue instead. Two sessions on one
# server can overlap, and so can one session: the current-figure download renders
# on a worker thread while the script thread is free to start a bundle.
# Re-entrant in case a span ever opens inside another.
KALEIDO_LOCK = threading.RLock()


class AnimationExportError(RuntimeError):
    """Frame rendering or encoding failed.

    The most common cause is a missing Chrome/Chromium for Kaleido; the message
    is surfaced to the user with a hint to fall back to the HTML export.
    """


class AnimationBudgetError(AnimationExportError):
    """The requested GIF is over this server's pixel budget.

    Raised before anything is rendered. A subclass so a caller that already
    handles :class:`AnimationExportError` keeps working, and one that wants to can
    tell "too big" apart from "Chrome is missing" — the message says what to change,
    and the browser-install hint would be the wrong advice.
    """


# Actionable remediation when Kaleido can't find a Chrome/Chromium binary — the
# usual cause of a failed GIF/MP4 (or static PNG/SVG/PDF) export. Worded for
# both installs: the frozen desktop bundle has no `kaleido_get_chrome` /
# `plotly_get_chrome` and no Python prompt, but `chromium_browser_path` finds an
# installed Chrome, Chromium or Edge there too.
CHROME_INSTALL_HINT = (
    "Image export needs Chrome, Chromium or Edge, and none was found. Install one "
    "and try again. With a pip install, you can also run `plotly_get_chrome -y`. "
    "The **HTML** export needs no browser."
)


# How often a render waiting on the warm server checks that the server is alive.
_WARM_POLL_S = 0.25


class RendererStoppedError(AnimationExportError):
    """Kaleido's warm server stopped before answering — usually because the
    browser it started closed at once."""


def warm_calc_fig(fig, opts: dict[str, Any]):
    """``kaleido.calc_fig_sync`` that cannot wait forever.

    The warm server runs in a thread of its own. When its browser fails to
    start, that thread ends with the error and ``calc_fig_sync`` blocks for an
    answer nobody will send — the frozen desktop app's hung "Render GIF".
    This sends the task the way ``calc_fig_sync`` does and checks the thread
    while it waits, raising :class:`RendererStoppedError` once it is gone.
    Without a running warm server (or with a Kaleido whose internals differ)
    it is :func:`cold_calc_fig` with the browser :func:`chromium_browser_path`
    finds.
    """
    try:
        from kaleido._sync_server import GlobalKaleidoServer, Task

        server = GlobalKaleidoServer()
        warm = (
            (server._thread, server._task_queue, server._return_queue, Task)
            if server.is_running()
            else None
        )
    except Exception:
        warm = None
    if warm is None:
        return cold_calc_fig(fig, opts, chromium_browser_path())
    thread, tasks, results, task_type = warm
    # A running server has its thread and both queues.
    assert thread is not None and tasks is not None and results is not None

    tasks.put(task_type("calc_fig", (fig,), {"opts": opts}))
    while True:
        try:
            result = results.get(timeout=_WARM_POLL_S)
            break
        except queue.Empty:
            if not thread.is_alive():
                raise RendererStoppedError(
                    "The browser that draws the frames closed right after it started."
                ) from None
    if isinstance(result, BaseException):
        raise result
    return result


def cold_calc_fig(fig: go.Figure, opts: dict[str, Any], path: str | None) -> bytes:
    """Draw one figure in a browser started for this call alone.

    The fallback when the warm server will not start. It opens the browser
    :func:`chromium_browser_path` found, which Kaleido's own search misses when
    that is a headless-only build. With no browser it is Plotly's ``to_image``,
    whose error says how to install Chrome. Call it holding ``KALEIDO_LOCK``:
    while a warm server runs, ``calc_fig_sync`` hands the figure to that server
    and ignores the path.
    """
    if path is None:
        return bytes(fig.to_image(**opts))
    import kaleido

    return bytes(kaleido.calc_fig_sync(fig, opts=opts, kopts={"path": path}))


def chromium_browser_path() -> str | None:
    """Return the browser every Kaleido export here opens, without launching it.

    ``Chromium.find_browser`` is Choreographer's complete discovery path: it
    honors ``BROWSER_PATH``, searches ``PATH``, checks platform-specific
    locations for Chrome, Chromium, Edge, Brave, and Vivaldi, and can fall back
    to Choreographer's managed Chrome download. We prefer a system browser: a
    stale managed download must not shadow a working installed Edge/Chrome.
    Between the two comes a headless-only build, which Choreographer does not
    look for (:func:`_headless_shell_path`).

    Passing the browser-info mapping to ``get_browser_path`` only searches for
    the mapping's *keys* (``chrome``, ``edge``, …), which misses both managed
    downloads and standard macOS app locations.
    """
    try:
        from choreographer.browsers.chromium import Chromium
    except Exception:
        return None

    def find(*, skip_local: bool) -> str | None:
        try:
            path = Chromium.find_browser(skip_local=skip_local)
        except Exception:
            return None
        return str(path) if path else None

    return find(skip_local=True) or _headless_shell_path() or find(skip_local=False)


#: Headless-only Chromium builds, which Choreographer does not search for:
#: Debian's package (what the hosted apps install from ``packages.txt``) and
#: Chrome for Testing's. They draw everything Kaleido asks for.
_HEADLESS_SHELL_NAMES = ("chromium-headless-shell", "chrome-headless-shell")
#: Where Debian's package puts the binary when no ``PATH`` entry points to it.
_DEBIAN_HEADLESS_SHELL = Path("/usr/lib/chromium/chromium-headless-shell")


def _headless_shell_path() -> str | None:
    """A headless-only Chromium on ``PATH`` or at Debian's location, if any."""
    for name in _HEADLESS_SHELL_NAMES:
        if found := shutil.which(name):
            return found
    if os.access(_DEBIAN_HEADLESS_SHELL, os.X_OK):
        return str(_DEBIAN_HEADLESS_SHELL)
    return None


def chrome_available() -> bool:
    """Whether Kaleido can find a compatible Chromium-family browser."""
    return chromium_browser_path() is not None


def mime_for(fmt: str) -> str:
    return _MIME[fmt.lower()]


def _elapsed_labels(fig: go.Figure, n_frames: int) -> list[str]:
    """Per-frame "elapsed reading time" labels, lifted from the slider steps.

    ``_animation_time_slider`` already computes one ``"X.Xs"`` label per frame, so
    we reuse them verbatim rather than recomputing onsets. Falls back to blanks if
    the figure has no slider (e.g. an empty animation).
    """
    sliders = fig.layout.sliders
    if sliders and sliders[0].steps:
        labels = [step.label or "" for step in sliders[0].steps]
        if len(labels) >= n_frames:
            return list(labels[:n_frames])
        return list(labels) + [""] * (n_frames - len(labels))
    return [""] * n_frames


def _static_base(fig: go.Figure) -> go.Figure:
    """A frameless deep copy of ``fig`` with interactive controls removed.

    The play/pause/restart buttons and the slider are meaningless in a rasterized
    clip. Leave them out of the copied layout and reclaim their reserved
    control band so the clip isn't topped by an empty
    strip; a slim margin remains for the "Elapsed" annotation. Only the control
    band is reclaimed: the other margins hold a title, a caption, a color bar or
    the coordinate-grid ticks, and are kept as they are. The replay's clock
    on ``layout.meta`` goes too — only the live player reads it, and it
    would otherwise ride into every frame Kaleido renders.
    """
    # Plotly copies each supplied property. Its layout.to_plotly_json() would
    # first deep-copy the entire sample history, even for a one-frame export.
    layout = {
        key: value
        for key, value in fig.layout._props.items()
        if key not in {"meta", "sliders", "updatemenus"}
    }
    base = go.Figure(data=fig.data, layout=layout)
    base.update_layout(
        margin=dict(t=int(fig.layout.margin.t or 0) - _control_band_trim(fig)),
        height=_static_height(fig),
    )
    return base


def _control_band_trim(fig: go.Figure) -> int:
    """How many px of top margin the stripped transport controls free up."""
    if not (fig.layout.sliders or fig.layout.updatemenus):
        return 0
    from .plots import _CONTROLS_MARGIN_PX

    top = int(fig.layout.margin.t or 0)
    return max(min(top, _CONTROLS_MARGIN_PX) - _STATIC_TOP_MARGIN_PX, 0)


def _static_height(fig: go.Figure) -> int:
    """The rasterized clip's height: the figure's, less the reclaimed control band.

    Its own function so the pixel budget can size a clip without deep-copying
    the figure (and every one of its frames) the way :func:`_static_base` must.
    """
    height = int(fig.layout.height or 600)
    return max(height - _control_band_trim(fig), _STATIC_TOP_MARGIN_PX + 1)


def _add_elapsed_annotation(base: go.Figure) -> int:
    """Append the clip's own "Elapsed" readout to ``base``; return its index.

    A separate entry, so each frame rewrites only its text. Passing
    ``annotations=[...]`` to ``update_layout`` instead *merges* into the existing
    array and stamps the readout over every caption, duration key and
    Illustration disclosure the figure already carries.
    """
    base.add_annotation(
        text="",
        name=_ELAPSED_ANNOTATION_NAME,
        x=0.99,
        y=1.0,
        xref="paper",
        yref="paper",
        xanchor="right",
        yanchor="bottom",
        showarrow=False,
        font=dict(size=14, color="#444"),
    )
    return len(base.layout.annotations) - 1


def _served_to_other_machines() -> bool:
    """Whether this export runs inside a Streamlit server others can reach.

    Outside a Streamlit runtime (a script, the CLI) the caller is on their own
    machine. Inside one, the answer is the server's own bind address — never the
    URL the browser reports, which the browser controls (see
    ``persistence.server_bound_to_loopback``).
    """
    try:
        from streamlit import runtime
    except Exception:  # pragma: no cover - streamlit is a hard dependency
        return False
    if not runtime.exists():
        return False
    from .persistence import server_bound_to_loopback

    return not server_bound_to_loopback()


def check_gif_budget(
    n_frames: int, width: int, height: int, scale: float, *, budget: int | None = None
) -> None:
    """Refuse a GIF whose frames would exceed the pixel budget.

    ``width``/``height`` are the clip's pixels at 1×; Kaleido multiplies both by
    ``scale``. ``budget`` defaults to :data:`GIF_PIXEL_BUDGET_HOSTED` inside a
    server other machines can reach and :data:`GIF_PIXEL_BUDGET_LOCAL` anywhere
    else. Raises :class:`AnimationBudgetError` naming the ways back under — MP4,
    fewer frames, a lower resolution — with the frame count that would fit at
    this scale, so the message is something to act on.
    """
    shared = budget is None and _served_to_other_machines()
    if budget is None:
        budget = GIF_PIXEL_BUDGET_HOSTED if shared else GIF_PIXEL_BUDGET_LOCAL
    per_frame = max(round(width * scale), 1) * max(round(height * scale), 1)
    total = int(n_frames) * per_frame
    if total <= budget:
        return
    fits = int(budget) // per_frame
    shorter = f"cap it at {fits} frames or fewer, or " if fits >= 1 else ""
    raise AnimationBudgetError(
        f"a {n_frames}-frame GIF at {width}×{height} px and {scale:g}× is "
        f"{total / 1e6:,.0f} megapixels, over the "
        f"{budget / 1e6:,.0f}-megapixel limit for one GIF"
        f"{' on this shared server' if shared else ''}. Choose MP4 instead, or "
        f"{shorter}lower the resolution."
    )


def clip_frame_count(
    n_frames: int, frame_duration_ms: float, fmt: str, max_frames: int | None = None
) -> int:
    """How many of a replay's ``n_frames`` a ``fmt`` clip renders.

    A frame shorter than the format can hold — one video frame at ``_MP4_FPS``,
    or ``_GIF_MIN_FRAME_MS`` for a GIF — would be held that long anyway and
    stretch the clip, so a fast replay keeps only as many frames as fit its
    runtime, each held a little longer. ``max_frames`` caps it further.
    Keep two display intervals where possible to show movement.
    """
    shortest = _GIF_MIN_FRAME_MS if fmt.lower() == "gif" else 1000.0 / _MP4_FPS
    fits = int(n_frames * frame_duration_ms / shortest + 1e-9)
    count = min(n_frames, max(2, fits))
    return (
        min(count, max_frames) if max_frames is not None and max_frames > 0 else count
    )


def _select_frames(n: int, max_frames: int | None) -> list[int]:
    """Indices of frames to render, evenly downsampled to ``max_frames``.

    Returns ``range(n)`` unchanged when no cap applies. Downsampling keeps the
    first and last frames (so the clip still starts empty and ends on the full
    scanpath) and spreads the rest evenly; callers scale the frame duration by
    ``n / len(selected)`` to preserve the overall runtime.
    """
    if max_frames is None or max_frames <= 0 or n <= max_frames:
        return list(range(n))
    return sorted({round(i) for i in np.linspace(0, n - 1, max_frames)})


def _frame_count(fig: go.Figure) -> int:
    meta = fig.layout.meta
    if isinstance(meta, dict) and meta.get(replay_frames.COMPACT):
        return len(meta["scanpath_frame_times_ms"])
    return len(fig.frames)


def _frame_updates(fig, indices):
    """Yield only the selected frames, expanding a compact history one frame at a time."""
    frames = fig.frames
    meta = fig.layout.meta
    if isinstance(meta, dict) and meta.get(replay_frames.COMPACT):
        terminal = frames[0].to_plotly_json()
        for k in indices:
            frame = replay_frames.at_time(
                terminal,
                meta[replay_frames.READINGS],
                meta["scanpath_frame_times_ms"][k],
                str(k),
            )
            yield k, zip(frame["traces"], frame["data"])
    else:
        for k in indices:
            frame = frames[k]
            slots = range(len(frame.data)) if frame.traces is None else frame.traces
            yield k, zip(slots, frame.data)


def render_png_frames(
    fig: go.Figure,
    *,
    scale: float = 1.0,
    show_elapsed: bool = True,
    frame_indices: list[int] | None = None,
    progress_callback: ProgressCallback | None = None,
) -> tuple[list[bytes], tuple[int, int]]:
    """Rasterize the animation's frames to PNG bytes via one persistent Kaleido browser.

    Returns ``(png_bytes_per_frame, (width, height))``. ``frame_indices`` selects a
    subset (for downsampling); defaults to every frame. ``progress_callback`` is
    called ``(done, total)`` after each frame so the UI can drive a progress bar.

    Raises :class:`AnimationExportError` if the figure has no frames, Kaleido is
    missing, the browser won't start, or a frame fails to render (e.g. no Chrome).
    """
    try:
        import kaleido
    except Exception as exc:  # pragma: no cover - import guard
        raise AnimationExportError(
            "Kaleido is not installed, so GIF and MP4 export is unavailable. Use "
            "the HTML export, or run `pip install kaleido`."
        ) from exc

    n_frames = _frame_count(fig)
    if not n_frames:
        raise AnimationExportError("This animation has no frames to export.")

    indices = frame_indices if frame_indices is not None else list(range(n_frames))
    base = _static_base(fig)
    width = int(fig.layout.width or 900)
    height = int(base.layout.height)
    elapsed = _elapsed_labels(fig, n_frames) if show_elapsed else None
    elapsed_index = _add_elapsed_annotation(base) if elapsed is not None else None

    # A single warm browser renders every frame fast; if it won't start, fall back
    # to per-frame cold renders (slow, ~10 s/frame) ONLY when Chrome is actually
    # present (a transient/port/profile issue), mirroring export._figure_renderer.
    # When Chrome is genuinely missing, abort early with the actionable hint.
    cold_fallback = False
    browser_path = chromium_browser_path()
    if browser_path is None:
        raise AnimationExportError(CHROME_INSTALL_HINT)
    with KALEIDO_LOCK:
        try:
            kaleido.start_sync_server(path=browser_path, silence_warnings=True)
        except Exception:
            cold_fallback = True

        pngs: list[bytes] = []
        try:
            for done, (k, updates) in enumerate(_frame_updates(fig, indices), start=1):
                for trace_idx, change in updates:
                    base.data[trace_idx].update(change)
                if elapsed_index is not None and elapsed is not None:
                    base.layout.annotations[
                        elapsed_index
                    ].text = f"Elapsed: {elapsed[k]}"
                try:
                    if cold_fallback:
                        png = cold_calc_fig(
                            base,
                            {
                                "format": "png",
                                "width": width,
                                "height": height,
                                "scale": scale,
                            },
                            browser_path,
                        )
                    else:
                        png = warm_calc_fig(
                            base,
                            {
                                "format": "png",
                                "width": width,
                                "height": height,
                                "scale": scale,
                            },
                        )
                except Exception as exc:
                    raise AnimationExportError(
                        CHROME_INSTALL_HINT
                        if not chrome_available()
                        else f"Frame {k + 1} of {n_frames} couldn't be drawn "
                        f"({exc}). Try again, or export the HTML replay."
                    ) from exc
                pngs.append(bytes(png))
                if progress_callback is not None:
                    progress_callback(done, len(indices))
        finally:
            if not cold_fallback:
                try:
                    kaleido.stop_sync_server(silence_warnings=True)
                except Exception:  # pragma: no cover - best-effort teardown
                    pass

    return pngs, (width, height)


def _load_rgb_frames(pngs: list[bytes]) -> list[np.ndarray]:
    from PIL import Image

    return [np.asarray(Image.open(io.BytesIO(b)).convert("RGB")) for b in pngs]


def encode_gif(
    pngs: Iterable[bytes], frame_duration_ms: float, *, loop: int = 0
) -> bytes:
    """Encode PNG frames into an animated GIF with a uniform per-frame delay.

    **Streams**: each PNG is decoded, quantized to a 256-color palette and
    written before the next is read, so memory holds one decoded frame and one
    palette frame, not the whole clip. Pillow's ``save(save_all=True)`` cannot
    do that — it keeps every normalized frame until the end to diff them — and
    handing it the decoded list on top costs ~10 MB per frame at 2× (measured
    ~4.6 GB for the default 250-frame cap at a large figure). The bytes written
    are Pillow's own multi-frame layout for this input: the global header comes
    from frame one, every later frame carries its own palette, each is stored
    whole (``disposal=2`` with no transparency never crops to a delta), and a frame
    identical to the one before it is folded into it with the durations summed —
    which is why this holds one frame back before writing it.

    GIF stores delays in whole centiseconds and Pillow truncates the rest, so each
    frame's delay is rounded against the running total instead: the clip keeps
    its length rather than losing up to 10 ms a frame.
    """
    from PIL import GifImagePlugin, Image, ImageChops

    duration = max(frame_duration_ms, _GIF_MIN_FRAME_MS)
    buf = io.BytesIO()
    pending: Image.Image | None = None
    pending_ms = 0
    wrote_header = False
    written_cs = 0

    def _flush() -> None:
        nonlocal wrote_header
        assert pending is not None  # flushed only once a frame is held
        info = {"duration": pending_ms, "disposal": 2, "loop": loop, "optimize": True}
        if not wrote_header:
            # `getheader` also normalizes the palette in place, so the frame and
            # the global colour table it writes agree.
            header, _used = GifImagePlugin.getheader(pending, info=dict(info))
            buf.write(b"".join(header))
            wrote_header = True
        else:
            info["include_color_table"] = True
        buf.write(b"".join(GifImagePlugin.getdata(pending, (0, 0), **info)))

    for i, png in enumerate(pngs):
        total_cs = round((i + 1) * duration / 10)
        delay_ms = 10 * (total_cs - written_cs)
        written_cs = total_cs
        with Image.open(io.BytesIO(png)) as decoded:
            frame = decoded.convert("RGB").convert("P", palette=Image.Palette.ADAPTIVE)
        if pending is not None:
            same = pending.getpalette() == frame.getpalette() and (
                ImageChops.subtract_modulo(frame, pending).getbbox() is None
            )
            if same:
                pending_ms += delay_ms
                continue
            _flush()
        pending, pending_ms = frame, delay_ms
    if pending is None:
        raise AnimationExportError("No frames to encode.")
    _flush()
    buf.write(b";")
    return stamp(buf.getvalue(), "gif")


def encode_mp4(pngs: list[bytes], frame_duration_ms: float) -> bytes:
    """Encode PNG frames into an H.264 MP4 whose runtime matches the on-screen replay.

    Every frame is held for ``frame_duration_ms``. An MP4 plays at one constant
    rate, so we encode at a fixed 60 fps and hold each animation frame for
    ``round(frame_duration_ms / (1000/60))`` video frames (at least one — a caller
    with shorter frames renders fewer of them, see :func:`clip_frame_count`). That
    reproduces durations from ~16 ms to several hundred ms accurately — the repeated
    frames are identical, so H.264 compresses them to near-nothing. Frames stream
    through the writer one at a time (repeats reuse the same array), so memory stays
    flat regardless of clip length. H.264 ``yuv420p`` needs even dimensions, so each
    frame is edge-padded to even width/height.
    """
    import os
    import tempfile

    import imageio

    if not pngs:
        raise AnimationExportError("No frames to encode.")

    dt_ms = 1000.0 / _MP4_FPS

    # Deliberately not a context manager: `delete=False` plus an immediate
    # close is how you reserve a path for ffmpeg to write. A `with` block
    # would delete the file before the encoder ever opened it.
    tmp = tempfile.NamedTemporaryFile(suffix=".mp4", delete=False)
    tmp.close()
    try:
        writer = imageio.get_writer(
            tmp.name,
            format="FFMPEG",
            mode="I",
            fps=_MP4_FPS,
            codec="libx264",
            pixelformat="yuv420p",
            macro_block_size=1,
            # The citation, in the container's tags (`file_citation`).
            output_params=mp4_metadata_args(),
        )
        try:
            pad = None
            # Error-diffuse the per-frame repeat count against the cumulative
            # target time so rounding never accumulates into runtime drift: the
            # clip lands on round(n * frame_duration / dt) video frames exactly.
            emitted = 0
            for i, b in enumerate(pngs):
                arr = _load_rgb_frames([b])[0]
                if pad is None:
                    h, w = arr.shape[:2]
                    pad = (h % 2, w % 2)
                if pad[0] or pad[1]:
                    arr = np.pad(arr, ((0, pad[0]), (0, pad[1]), (0, 0)), mode="edge")
                target_total = round((i + 1) * frame_duration_ms / dt_ms)
                reps = max(1, target_total - emitted)
                emitted += reps
                for _ in range(reps):
                    writer.append_data(arr)
        finally:
            writer.close()
        with open(tmp.name, "rb") as fh:
            return fh.read()
    except AnimationExportError:
        raise
    except Exception as exc:
        raise AnimationExportError(
            f"The MP4 couldn't be made ({exc}). Try GIF, or the HTML replay."
        ) from exc
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:  # pragma: no cover - best-effort cleanup
            pass


def export_animation(
    fig: go.Figure,
    *,
    fmt: str,
    frame_duration_ms: float | None = None,
    scale: float = 1.0,
    show_elapsed: bool = True,
    max_frames: int | None = None,
    progress_callback: ProgressCallback | None = None,
    status_callback: StatusCallback | None = None,
) -> bytes:
    """Render a scanpath-animation figure to GIF or MP4 bytes.

    Args:
        fig: a replay from ``scanpath_studio.animate_scanpath`` (it must have frames).
        fmt: ``"gif"`` or ``"mp4"``.
        frame_duration_ms: uniform per-frame duration. By default the replay's
            own (:func:`plots.animation_clip_frame_ms`), so the clip lasts what
            the on-screen replay does — ``reading span / playback speed``.
            Required for a figure ``animate_scanpath`` didn't build.
        scale: Kaleido render scale (1.0 = on-screen px; <1 is faster/smaller,
            >1 is crisper/larger).
        show_elapsed: draw the "Elapsed: X.Xs" readout in the top margin.
        max_frames: cap the number of rendered images while preserving clip duration.
            Each image shows the latest replay state at the start of its display
            interval, and the last image shows the complete scanpath. With a
            coarse cap, a fixation that begins between two images first shows
            in the later one.
        progress_callback: ``(done, total)`` after each rendered frame.

    Raises:
        ValueError: unknown ``fmt``, or no ``frame_duration_ms`` for a figure that
            carries no replay clock.
        AnimationBudgetError: a GIF over :func:`check_gif_budget`'s pixel budget,
            raised before any frame is rendered.
        AnimationExportError: rendering or encoding failed.
    """
    started = perf_counter()
    fmt = fmt.lower()
    if fmt not in VIDEO_FORMATS:
        raise ValueError(
            f"Unsupported format {fmt!r}; expected one of {VIDEO_FORMATS}."
        )

    if frame_duration_ms is None:
        from .plots import animation_clip_frame_ms

        frame_duration_ms = animation_clip_frame_ms(fig)
        if frame_duration_ms is None:
            raise ValueError(
                "This figure carries no replay clock (it wasn't built by "
                "make_scanpath_animation); pass frame_duration_ms."
            )

    n_total = _frame_count(fig)
    if frame_duration_ms <= 0 or not np.isfinite(frame_duration_ms):
        raise ValueError("Frame duration must be a positive finite time in ms.")
    count = clip_frame_count(n_total, frame_duration_ms, fmt, max_frames)
    effective_duration = (
        frame_duration_ms * n_total / count if count else frame_duration_ms
    )
    meta = fig.layout.meta if isinstance(fig.layout.meta, dict) else {}
    times = meta.get("scanpath_frame_times_ms")
    if times and len(times) == n_total and times[-1] > 0 and count:
        # Each image holds until the next output slot. Pick the state that was
        # already visible at its start, using the encoder's actual timebase.
        # The last slot ends where the replay does, so its image is the final
        # frame: the clip always ends on the complete scanpath.
        tick = 10.0 if fmt == "gif" else 1000.0 / _MP4_FPS
        hold = (
            max(effective_duration, _GIF_MIN_FRAME_MS)
            if fmt == "gif"
            else effective_duration
        )
        slot_ms = np.rint(np.arange(count) * hold / tick) * tick
        reading_times = slot_ms * times[-1] / (frame_duration_ms * n_total)
        indices = (
            (np.searchsorted(times, reading_times, side="right") - 1)
            .clip(0, n_total - 1)
            .tolist()
        )
        indices[-1] = n_total - 1
    else:
        indices = _select_frames(n_total, count)

    emit_status(
        status_callback,
        ExportStage.PREPARING,
        f"Preparing {len(indices)} animation frames…",
        started_at=started,
    )
    try:
        if fmt == "gif" and indices:
            # Refuse before Chrome starts, not after the frames are made.
            check_gif_budget(
                len(indices), int(fig.layout.width or 900), _static_height(fig), scale
            )
        emit_status(
            status_callback,
            ExportStage.STARTING_RENDERER,
            "Starting the browser that draws the frames…",
            started_at=started,
        )

        def _on_frame(done: int, total: int) -> None:
            if progress_callback is not None:
                progress_callback(done, total)
            emit_status(
                status_callback,
                ExportStage.RASTERIZING,
                f"Rendered frame {done}/{total}…",
                started_at=started,
                completed=done,
                total=total,
            )

        pngs, _size = render_png_frames(
            fig,
            scale=scale,
            show_elapsed=show_elapsed,
            frame_indices=indices,
            progress_callback=_on_frame,
        )
        emit_status(
            status_callback,
            ExportStage.ENCODING_WRITING,
            f"Encoding {fmt.upper()}…",
            started_at=started,
        )
        result = (
            encode_gif(pngs, effective_duration)
            if fmt == "gif"
            else encode_mp4(pngs, effective_duration)
        )
        emit_status(
            status_callback,
            ExportStage.FINALIZING,
            "Finishing the animation…",
            started_at=started,
        )
        result = bytes(result)
        emit_status(
            status_callback,
            ExportStage.READY,
            "Animation is ready to download.",
            started_at=started,
            completed=len(indices),
            total=len(indices),
        )
        return result
    except Exception as exc:
        emit_status(
            status_callback,
            ExportStage.ERROR,
            "Animation export failed.",
            started_at=started,
            error=str(exc),
        )
        raise
