"""What a figure file is, read from its path and its size options.

`api.save_figure` writes one, and the CLI's `render` reads it before loading any
data, so the two refuse the same combinations in the same words — each naming
the options as its own surface spells them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

#: The scale a PNG, SVG or PDF is rendered at when none is given.
IMAGE_SCALE = 2.0
#: The scale a GIF or MP4 is rendered at when none is given: the on-screen size,
#: as the app's Export → Replay sets it.
VIDEO_SCALE = 1.0
#: A publication figure's width when none is given.
PUBLICATION_WIDTH_MM = 170.0


@dataclass(frozen=True, kw_only=True)
class Interactive:
    """An ``.html`` page: the figure itself, or a replay on its own player."""


@dataclass(frozen=True, kw_only=True)
class Image:
    """A ``.png``, ``.svg`` or ``.pdf`` at a size in px times a scale."""

    fmt: Literal["png", "svg", "pdf"]
    width: int | None
    height: int | None
    scale: float
    compact: bool


@dataclass(frozen=True, kw_only=True)
class PrintImage:
    """A ``.png`` at a print width, with its dpi written into the file; the
    figure is drawn at ``width`` x ``height`` px and scaled to the print width."""

    print_width: float
    unit: Literal["mm", "in"]
    dpi: int | None
    width: int | None
    height: int | None
    compact: bool


@dataclass(frozen=True, kw_only=True)
class PanelProof:
    """A split comparison as an ``.svg`` at its manuscript width."""

    width_mm: float


@dataclass(frozen=True, kw_only=True)
class Publication:
    """An editable ``.publication.json`` recipe or ``.publication.html`` editor."""

    width_mm: float
    dpi: int | None


@dataclass(frozen=True, kw_only=True)
class Video:
    """A replay drawn frame by frame as a ``.gif`` or ``.mp4``."""

    fmt: Literal["gif", "mp4"]
    scale: float
    max_frames: int | None


FigureOutput = Interactive | Image | PrintImage | PanelProof | Publication | Video


def _publication(
    *,
    sized: bool,
    width_mm: float | None,
    width_in: float | None,
    dpi: int | None,
    spell: Callable[[str], str],
) -> Publication:
    """A publication figure; ``sized`` says a px size, scale or proof width was
    given, which it has no use for."""
    if sized:
        raise ValueError(
            f"Use {spell('width_mm')} or {spell('width_in')} to size a "
            "publication figure."
        )
    mm = width_in * 25.4 if width_in is not None else width_mm
    return Publication(width_mm=PUBLICATION_WIDTH_MM if mm is None else mm, dpi=dpi)


def _panel_proof(
    suffix: str, width_mm: float, *, sized: bool, spell: Callable[[str], str]
) -> PanelProof:
    """A panel proof; ``sized`` says another size option was given."""
    if suffix != ".svg":
        raise ValueError(
            f"{spell('proof_width_mm')} writes a comparison SVG; save as .svg."
        )
    if sized:
        raise ValueError(
            f"A panel proof takes its size from {spell('proof_width_mm')} alone."
        )
    if not 1 <= width_mm <= 2000:
        raise ValueError(f"{spell('proof_width_mm')} must be 1 to 2000 mm.")
    return PanelProof(width_mm=width_mm)


def _sized_file(  # noqa: PLR0913 — the size options `figure_output` takes
    suffix: str,
    *,
    scale: float | None,
    width: int | None,
    height: int | None,
    width_mm: float | None,
    width_in: float | None,
    dpi: int | None,
    compact_png: bool,
    max_frames: int | None,
    spell: Callable[[str], str],
) -> FigureOutput:
    """An HTML, image or video file, once the size options agree with it."""
    printed = width_mm is not None or width_in is not None
    if dpi is not None and not printed:
        raise ValueError(
            f"{spell('dpi')} is the resolution of a print width: pass "
            f"{spell('width_mm')} or {spell('width_in')} too."
        )
    if printed and suffix != ".png":
        raise ValueError(
            f"{spell('width_mm')} / {spell('width_in')} size a PNG or a publication "
            f"figure; save as .png, or size other formats with {spell('width')}, "
            f"{spell('height')} and {spell('scale')}."
        )
    match suffix:
        case ".html":
            return Interactive()
        case ".gif" | ".mp4":
            if width is not None or height is not None:
                raise ValueError(
                    f"A GIF or MP4 keeps the replay's own size; set {spell('scale')} "
                    f"instead of {spell('width')} / {spell('height')}."
                )
            return Video(
                fmt="gif" if suffix == ".gif" else "mp4",
                scale=VIDEO_SCALE if scale is None else scale,
                max_frames=max_frames,
            )
        case ".png" if printed:
            unit: Literal["mm", "in"] = "mm" if width_mm is not None else "in"
            return PrintImage(
                print_width=float(width_mm if width_mm is not None else width_in or 0),
                unit=unit,
                dpi=dpi,
                width=width,
                height=height,
                compact=compact_png,
            )
        case ".png" | ".svg" | ".pdf":
            fmt: Literal["png", "svg", "pdf"] = (
                "png" if suffix == ".png" else "svg" if suffix == ".svg" else "pdf"
            )
            return Image(
                fmt=fmt,
                width=width,
                height=height,
                scale=IMAGE_SCALE if scale is None else scale,
                compact=compact_png,
            )
        case _:
            raise ValueError(
                "A figure is written as .html, .png, .svg, .pdf, .gif or .mp4, "
                f"not {suffix!r}."
            )


def figure_output(  # noqa: PLR0913 — save_figure's size keywords
    path: str | Path,
    *,
    scale: float | None = None,
    width: int | None = None,
    height: int | None = None,
    width_mm: float | None = None,
    width_in: float | None = None,
    dpi: int | None = None,
    proof_width_mm: float | None = None,
    compact_png: bool = False,
    max_frames: int | None = None,
    spell: Callable[[str], str] = str,
) -> FigureOutput:
    """The file ``path`` names, sized by the options given.

    ``spell`` writes an option's name as the caller's surface does — the CLI
    passes its flags — for the messages.

    Raises:
        ValueError: The path names no figure format, or two options conflict.
    """
    name, suffix = Path(path).name.lower(), Path(path).suffix.lower()
    conflicts = (
        (
            width_mm is not None and width_in is not None,
            f"Pass {spell('width_mm')} or {spell('width_in')}, not both.",
        ),
        (
            compact_png and suffix != ".png",
            f"{spell('compact_png')} compresses a PNG; save as .png.",
        ),
        (
            max_frames is not None and suffix not in (".gif", ".mp4"),
            f"{spell('max_frames')} caps a GIF's or an MP4's frames; save as .gif "
            "or .mp4.",
        ),
    )
    if max_frames is not None and max_frames < 1:
        raise ValueError(f"{spell('max_frames')} must be 1 or more.")
    for conflict, message in conflicts:
        if conflict:
            raise ValueError(message)
    px_sized = any(v is not None for v in (scale, width, height))
    if name.endswith((".publication.json", ".publication.html")):
        return _publication(
            sized=px_sized or proof_width_mm is not None,
            width_mm=width_mm,
            width_in=width_in,
            dpi=dpi,
            spell=spell,
        )
    if proof_width_mm is not None:
        printed = width_mm is not None or width_in is not None
        return _panel_proof(
            suffix,
            proof_width_mm,
            sized=px_sized or printed or dpi is not None,
            spell=spell,
        )
    return _sized_file(
        suffix,
        scale=scale,
        width=width,
        height=height,
        width_mm=width_mm,
        width_in=width_in,
        dpi=dpi,
        compact_png=compact_png,
        max_frames=max_frames,
        spell=spell,
    )
