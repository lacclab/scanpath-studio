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

#: The scale a PNG, SVG or PDF is rendered at when no size is given.
IMAGE_SCALE = 2.0
#: The scale a GIF or MP4 is rendered at when none is given: the on-screen size,
#: as the app's Export → Current figure starts a replay at.
VIDEO_SCALE = 1.0
#: A publication figure's width when none is given.
PUBLICATION_WIDTH_MM = 170.0


@dataclass(frozen=True, kw_only=True)
class Interactive:
    """An ``.html`` page: the figure itself, or a replay on its own player."""


@dataclass(frozen=True, kw_only=True)
class Image:
    """A ``.png``, ``.svg`` or ``.pdf``: the figure's own size, or the ``width`` and
    ``height`` in px it is enlarged or shrunk to, times a scale."""

    fmt: Literal["png", "svg", "pdf"]
    width: int | None
    height: int | None
    scale: float
    compact: bool


@dataclass(frozen=True, kw_only=True)
class PrintImage:
    """A ``.png`` at a print width, with its dpi written into the file."""

    print_width: float
    unit: Literal["mm", "in"]
    dpi: int | None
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
    frame_cap: int | None


FigureOutput = Interactive | Image | PrintImage | PanelProof | Publication | Video


@dataclass(frozen=True, kw_only=True)
class Sizes:
    """The size options a figure file is saved with, as `api.save_figure` takes
    them; ``None`` is "not given"."""

    scale: float | None = None
    width: int | None = None
    height: int | None = None
    width_mm: float | None = None
    width_in: float | None = None
    dpi: int | None = None
    proof_width_mm: float | None = None
    compact_png: bool = False
    frame_cap: int | None = None

    @property
    def printed(self) -> bool:
        """Is a print width given?"""
        return self.width_mm is not None or self.width_in is not None

    @property
    def px_sized(self) -> bool:
        """Is a px size or a scale given?"""
        return any(v is not None for v in (self.scale, self.width, self.height))


def _publication(sizes: Sizes, spell: Callable[[str], str]) -> Publication:
    """A publication figure, which takes a print width and dpi and nothing else."""
    if sizes.px_sized or sizes.proof_width_mm is not None:
        raise ValueError(
            f"Use {spell('width_mm')} or {spell('width_in')} to size a "
            "publication figure."
        )
    if sizes.width_in is not None:
        mm = sizes.width_in * 25.4
    else:
        mm = PUBLICATION_WIDTH_MM if sizes.width_mm is None else sizes.width_mm
    return Publication(width_mm=mm, dpi=sizes.dpi)


def _panel_proof(
    suffix: str, width_mm: float, sizes: Sizes, spell: Callable[[str], str]
) -> PanelProof:
    """A panel proof, which takes its size from ``width_mm`` alone."""
    if suffix != ".svg":
        raise ValueError(
            f"{spell('proof_width_mm')} writes a comparison SVG; save as .svg."
        )
    if sizes.px_sized or sizes.printed or sizes.dpi is not None:
        raise ValueError(
            f"A panel proof takes its size from {spell('proof_width_mm')} alone."
        )
    if not 1 <= width_mm <= 2000:
        raise ValueError(f"{spell('proof_width_mm')} must be 1 to 2000 mm.")
    return PanelProof(width_mm=width_mm)


def _video(suffix: str, sizes: Sizes, spell: Callable[[str], str]) -> Video:
    """A GIF or MP4, which keeps the replay's own size times a scale."""
    if sizes.printed or any(
        v is not None for v in (sizes.width, sizes.height, sizes.dpi)
    ):
        raise ValueError(
            f"A GIF or MP4 keeps the replay's own size; set {spell('scale')} "
            "to resize it."
        )
    return Video(
        fmt="gif" if suffix == ".gif" else "mp4",
        scale=VIDEO_SCALE if sizes.scale is None else sizes.scale,
        frame_cap=sizes.frame_cap,
    )


def _print_image(sizes: Sizes, spell: Callable[[str], str]) -> PrintImage:
    """A PNG at a print width, which replaces every size in px."""
    if sizes.px_sized:
        raise ValueError(
            f"{spell('width_mm')} / {spell('width_in')} set the PNG's size; leave "
            f"out {spell('width')}, {spell('height')} and {spell('scale')}."
        )
    if sizes.width_mm is not None:
        unit: Literal["mm", "in"] = "mm"
        width = sizes.width_mm
    else:
        unit, width = "in", sizes.width_in or 0.0
    return PrintImage(
        print_width=float(width),
        unit=unit,
        dpi=sizes.dpi,
        compact=sizes.compact_png,
    )


def _sized_file(suffix: str, sizes: Sizes, spell: Callable[[str], str]) -> FigureOutput:
    """An HTML, image or video file, once the size options agree with it."""
    if suffix in (".gif", ".mp4"):
        return _video(suffix, sizes, spell)
    if sizes.dpi is not None and not sizes.printed:
        raise ValueError(
            f"{spell('dpi')} is the resolution of a print width: pass "
            f"{spell('width_mm')} or {spell('width_in')} too."
        )
    if sizes.printed and suffix != ".png":
        raise ValueError(
            f"{spell('width_mm')} / {spell('width_in')} size a PNG or a publication "
            f"figure; save as .png, or size other formats with {spell('width')}, "
            f"{spell('height')} and {spell('scale')}."
        )
    match suffix:
        case ".html":
            return Interactive()
        case ".png" if sizes.printed:
            return _print_image(sizes, spell)
        case ".png" | ".svg" | ".pdf":
            fmt: Literal["png", "svg", "pdf"] = (
                "png" if suffix == ".png" else "svg" if suffix == ".svg" else "pdf"
            )
            own_size = sizes.width is None and sizes.height is None
            return Image(
                fmt=fmt,
                width=sizes.width,
                height=sizes.height,
                scale=(IMAGE_SCALE if own_size else 1.0)
                if sizes.scale is None
                else sizes.scale,
                compact=sizes.compact_png,
            )
        case _:
            raise ValueError(
                "A figure is written as .html, .png, .svg, .pdf, .gif or .mp4, "
                f"not {suffix!r}."
            )


def figure_output(
    path: str | Path, sizes: Sizes = Sizes(), *, spell: Callable[[str], str] = str
) -> FigureOutput:
    """The file ``path`` names, sized by ``sizes``.

    ``spell`` writes an option's name as the caller's surface does — the CLI
    passes its flags — for the messages.

    Raises:
        ValueError: The path names no figure format, or two options conflict.
    """
    name, suffix = Path(path).name.lower(), Path(path).suffix.lower()
    if not suffix:
        raise ValueError(
            "A figure is written as .html, .png, .svg, .pdf, .gif or .mp4, "
            f"not {Path(path).name!r}."
        )
    conflicts = (
        (
            any(px is not None and px < 1 for px in (sizes.width, sizes.height)),
            f"{spell('width')} and {spell('height')} must be 1 or more.",
        ),
        (
            sizes.scale is not None and sizes.scale <= 0,
            f"{spell('scale')} must be above 0.",
        ),
        (
            sizes.width_mm is not None and sizes.width_in is not None,
            f"Pass {spell('width_mm')} or {spell('width_in')}, not both.",
        ),
        (
            sizes.compact_png and suffix != ".png",
            f"{spell('compact_png')} compresses a PNG; save as .png.",
        ),
        (
            sizes.frame_cap is not None and suffix not in (".gif", ".mp4"),
            f"{spell('frame_cap')} caps a GIF's or an MP4's frames; save as .gif "
            "or .mp4.",
        ),
        (
            sizes.frame_cap is not None and sizes.frame_cap < 1,
            f"{spell('frame_cap')} must be 1 or more.",
        ),
    )
    for conflict, message in conflicts:
        if conflict:
            raise ValueError(message)
    if name.endswith((".publication.json", ".publication.html")):
        return _publication(sizes, spell)
    if sizes.proof_width_mm is not None:
        return _panel_proof(suffix, sizes.proof_width_mm, sizes, spell)
    return _sized_file(suffix, sizes, spell)
