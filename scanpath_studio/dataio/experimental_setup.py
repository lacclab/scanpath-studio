"""Display geometry and stimulus typography: conversions, and the per-dataset
setup a corpus was recorded with.

Deliberately pure — no Streamlit, no pandas. That is what lets the headless API,
the wizard and the comparison figure all share one notion of "what screen was
this recorded on", and it keeps the type reachable from `api.py` without
importing `app`.

Two things live here:

* the conversions (`dpi_from_width`, `font_pt_to_px`, `pixels_per_degree`);
* `SetupSnapshot` — one dataset's canvas / physical size / typography, each of
  the three groups carrying a `Provenance` saying *how we know it*.

The provenance is the point. An uploaded corpus that never recorded its monitor
does not silently inherit a 2560x1440 guess: its snapshot records that the
screen was ``ASSUMED``, and anything derived from a ``SKIPPED`` group
(px/degree, pt->px) resolves to ``None`` so a caller hides it rather than
printing a number computed from a default.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, TypeVar

# Defaults duplicated from ``figure_style.py`` rather than imported: this module is
# the pure bottom of the dependency graph and must stay importable on its own.
_DEFAULT_CANVAS = (2560, 1440)
_DEFAULT_MONITOR_WIDTH_MM = 597.0
_DEFAULT_VIEWING_DISTANCE_MM = 800.0
_DEFAULT_BASE_FONT_SIZE = 16
_DEFAULT_FONT_FAMILY = "monospace"
_DEFAULT_LINE_SPACING = 3.0


def dpi_from_width(width_px: float, width_mm: float) -> float:
    """Horizontal display DPI from pixel and physical widths."""
    if width_px <= 0 or width_mm <= 0:
        raise ValueError("display widths must be positive")
    return float(width_px) / (float(width_mm) / 25.4)


def font_pt_to_px(font_pt: float, dpi: float) -> float:
    """CSS/monitor pixels corresponding to a point size at ``dpi``."""
    if font_pt <= 0 or dpi <= 0:
        raise ValueError("font size and DPI must be positive")
    return float(font_pt) * float(dpi) / 72.0


# --- One font vocabulary for the Recording setup and the rail -----------------
# The dataset's typeface is asked on the add / edit screens' *Font* line and
# adjusted on 📄 Stimulus → Text; both offer these fonts, in this order, and
# both size text in the same two units over the same ranges.

#: The fonts offered by name, each with the generic family the browser falls
#: back to when the font itself is not installed.
STIMULUS_FONTS = {
    "Courier New": "monospace",
    "Consolas": "monospace",
    "Lucida Console": "monospace",
    "Menlo": "monospace",
    "Monaco": "monospace",
    "DejaVu Sans Mono": "monospace",
    "Arial": "sans-serif",
    "Helvetica": "sans-serif",
    "Verdana": "sans-serif",
    "Calibri": "sans-serif",
    "Times New Roman": "serif",
    "Georgia": "serif",
}
#: The choice that draws the generic ``monospace`` (the setup's *Not sure*).
GENERIC_FONT = "Generic monospace"
#: The choice that draws a CJK / Hebrew / Arabic-capable Noto Sans stack.
MULTILINGUAL_FONT = "Multilingual (Noto Sans)"
MULTILINGUAL_FONT_STACK = (
    "'Noto Sans', 'Noto Sans Hebrew', 'Noto Sans Arabic', "
    "'Noto Sans CJK SC', 'Arial Unicode MS', sans-serif"
)
#: The choice whose font is typed: a font name, or a CSS font stack.
OTHER_FONT = "Other font…"
#: Every font choice, in the order both screens list them.
FONT_CHOICES = (GENERIC_FONT, *STIMULUS_FONTS, MULTILINGUAL_FONT, OTHER_FONT)
_GENERIC_FAMILIES = {"monospace", "sans-serif", "serif", "cursive", "fantasy"}
_QUOTES = "'\""

#: The two units a font size is given in, and the range each is offered over
#: (`settings_kinds.BOUNDS` clamps a link's sizes to the same).
FONT_UNITS = ("px", "pt")
FONT_PX_RANGE = (6, 72)
FONT_PT_RANGE = (4.0, 144.0)


def stimulus_font_css(name: str) -> str:
    """``"Courier New"`` → ``"'Courier New', monospace"``: the font, then the
    generic family it belongs to, so a machine without it still draws close.

    Text that is already a CSS stack (it holds a comma) is kept as given, and
    nothing named — or a bare generic family — is the generic font."""
    text = str(name or "").strip()
    if "," in text:
        return text
    text = text.strip(_QUOTES)
    if not text or text in _GENERIC_FAMILIES:
        return _DEFAULT_FONT_FAMILY
    return f"'{text}', {STIMULUS_FONTS.get(text, 'monospace')}"


def stimulus_font_name(css: str | None) -> str | None:
    """The named font a CSS stack starts with, or ``None`` for a generic one."""
    first = str(css or "").split(",")[0].strip().strip(_QUOTES)
    return None if not first or first in _GENERIC_FAMILIES else first


def font_choice(css: str | None) -> str:
    """Which of :data:`FONT_CHOICES` draws ``css`` (:data:`OTHER_FONT` when
    none does exactly)."""
    text = str(css or "").strip()
    if not text or text == _DEFAULT_FONT_FAMILY:
        return GENERIC_FONT
    if text == MULTILINGUAL_FONT_STACK:
        return MULTILINGUAL_FONT
    name = stimulus_font_name(text)
    if name in STIMULUS_FONTS and text == stimulus_font_css(name):
        return name
    return OTHER_FONT


def font_choice_css(choice: str, other: str = "") -> str:
    """The CSS ``font-family`` a choice draws; ``other`` is the typed font of
    :data:`OTHER_FONT`."""
    if choice == MULTILINGUAL_FONT:
        return MULTILINGUAL_FONT_STACK
    if choice == OTHER_FONT:
        return stimulus_font_css(other)
    if choice in STIMULUS_FONTS:
        return stimulus_font_css(choice)
    return _DEFAULT_FONT_FAMILY


def font_other_text(css: str | None) -> str:
    """What the typed-font box shows for ``css``: a font's bare name when it is
    drawn with its own fallback, else the CSS as it is."""
    text = str(css or "").strip()
    if not text or text == _DEFAULT_FONT_FAMILY:
        return ""
    name = stimulus_font_name(text)
    if name is not None and text == stimulus_font_css(name):
        return name
    return text


def font_size_px(size: float, unit: str, dpi: float | None) -> int:
    """A font size in ``unit`` as whole screen pixels, within :data:`FONT_PX_RANGE`.

    Points convert through ``dpi`` (px = pt × DPI ÷ 72). With no ``dpi`` — the
    setup's physical size is off — a point size is read as pixels, since a DPI
    computed from a default width would be a guess."""
    value = float(size)
    if unit == "pt" and dpi is not None and dpi > 0 and value > 0:
        value = font_pt_to_px(value, dpi)
    return int(min(max(round(value), FONT_PX_RANGE[0]), FONT_PX_RANGE[1]))


def pixels_per_degree(
    viewing_distance_mm: float, width_px: float, width_mm: float
) -> float:
    """Pixels subtending one visual degree at the configured setup."""
    if viewing_distance_mm <= 0:
        raise ValueError("viewing distance must be positive")
    px_per_mm = float(width_px) / float(width_mm)
    mm_per_degree = 2.0 * float(viewing_distance_mm) * math.tan(math.radians(0.5))
    return px_per_mm * mm_per_degree


_HEX_COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def _hex_color(value: object) -> str | None:
    """``value`` as a lower-case ``#rrggbb``, or ``None`` when it is not one."""
    if isinstance(value, str) and _HEX_COLOR.fullmatch(value.strip()):
        return value.strip().lower()
    return None


#: What a field falls back to, and the number type it parses to.
_Kept = TypeVar("_Kept")
_Number = TypeVar("_Number", int, float)


class Provenance(StrEnum):
    """How a setup group's values came to be what they are.

    ``StrEnum`` so a member serializes as its own value — the share param, the
    saved-config section and ``plot_config.json`` all write bare strings.
    """

    MEASURED = "measured"
    """The user knows the values, or the corpus declares them."""
    ESTIMATED = "estimated"
    """Derived from the uploaded data (a lower bound, not the real screen)."""
    ASSUMED = "assumed"
    """A named default was taken."""
    SKIPPED = "skipped"
    """Declined; everything derived from this group is hidden, not guessed."""


#: The three groups a user answers in the wizard's Recording-setup step, in the
#: order they are asked. ``geometry`` is the only one that may be skipped.
SETUP_GROUPS: tuple[str, ...] = ("screen", "geometry", "text")

#: Short names used on the wire (``setup_prov=screen:assumed,geom:skipped,...``).
#: Kept separate from ``SETUP_GROUPS`` so the param stays compact without
#: renaming the group everywhere else.
_GROUP_WIRE_NAMES: dict[str, str] = {
    "screen": "screen",
    "geometry": "geom",
    "text": "text",
}
_WIRE_NAME_GROUPS: dict[str, str] = {v: k for k, v in _GROUP_WIRE_NAMES.items()}

#: Each setup group's heading, as the add and edit screens, the read-only
#: summary and every message that names a group draw it — the one copy.
SETUP_GROUP_LABELS: dict[str, str] = {
    "screen": "Screen",
    "geometry": "Monitor width",
    "text": "Text size",
}


@dataclass(frozen=True)
class SetupSnapshot:
    """The screen and typography one dataset was set up with.

    Every field is a resolved value — a snapshot never carries "unknown". What
    it carries instead is the per-group ``Provenance``, so a reader can tell a
    measured 1680x1050 from an assumed one and, for a ``SKIPPED`` group, decline
    to show the quantities that would otherwise be invented (`dpi`,
    `px_per_degree`, `stimulus_font_px`).
    """

    canvas_width: int = _DEFAULT_CANVAS[0]
    canvas_height: int = _DEFAULT_CANVAS[1]
    monitor_width_mm: float = _DEFAULT_MONITOR_WIDTH_MM
    viewing_distance_mm: float = _DEFAULT_VIEWING_DISTANCE_MM
    base_font_size: int = _DEFAULT_BASE_FONT_SIZE
    font_family: str = _DEFAULT_FONT_FAMILY
    line_spacing: float = _DEFAULT_LINE_SPACING
    scale_text_to_boxes: bool = True
    # The colors the text was shown in, as ``#rrggbb``, both or neither: one alone
    # could leave the figure's own text unreadable. ``None``: not recorded, so the
    # figure keeps its own.
    text_color: str | None = None
    background_color: str | None = None
    # Scalar fields keep the snapshot hashable. Older files recorded the width's
    # provenance without saying how the viewing distance was established.
    screen_provenance: Provenance = Provenance.ASSUMED
    geometry_provenance: Provenance = Provenance.ASSUMED
    text_provenance: Provenance = Provenance.ASSUMED
    viewing_distance_provenance: Provenance | None = Provenance.ASSUMED

    def __post_init__(self) -> None:
        for name in ("text_color", "background_color"):
            value = getattr(self, name)
            color = _hex_color(value)
            if value is not None and color is None:
                raise ValueError(
                    f"{name}={value!r}: expected a color as '#rrggbb', or None."
                )
            object.__setattr__(self, name, color)
        if (self.text_color is None) != (self.background_color is None):
            raise ValueError("Give text_color and background_color together.")

    # -- derived ---------------------------------------------------------------

    @classmethod
    def from_canvas(cls, canvas: tuple[int, int] | None) -> SetupSnapshot | None:
        """The screen the caller specified, with the other groups at their defaults."""
        if canvas is None:
            return None
        return cls(
            canvas_width=canvas[0],
            canvas_height=canvas[1],
            screen_provenance=Provenance.MEASURED,
        )

    @property
    def provenance(self) -> dict[str, Provenance]:
        """Group -> provenance, in ``SETUP_GROUPS`` order."""
        return {
            "screen": self.screen_provenance,
            "geometry": self.geometry_provenance,
            "text": self.text_provenance,
        }

    @property
    def dpi(self) -> float | None:
        """Horizontal DPI, or ``None`` when the physical size was skipped.

        A DPI computed from a default monitor width is a guess wearing a
        number's clothes, so a skipped geometry group yields nothing at all.
        """
        if self.geometry_provenance is Provenance.SKIPPED:
            return None
        try:
            return dpi_from_width(self.canvas_width, self.monitor_width_mm)
        except ValueError:
            return None

    @property
    def px_per_degree(self) -> float | None:
        """Pixels per degree of visual angle, or ``None`` when skipped."""
        if Provenance.SKIPPED in (
            self.geometry_provenance,
            self.viewing_distance_provenance,
        ):
            return None
        try:
            return pixels_per_degree(
                self.viewing_distance_mm, self.canvas_width, self.monitor_width_mm
            )
        except (ValueError, ZeroDivisionError):
            return None

    @property
    def measured_px_per_degree(self) -> float | None:
        """Conversion for analysis, only when all three inputs are measured.

        The setup preview can still show an estimate via ``px_per_degree``.
        A screen inferred from gaze points or a default viewing distance
        cannot establish the visual angle of a recorded saccade.
        """
        if not all(
            origin is Provenance.MEASURED
            for origin in (
                self.screen_provenance,
                self.geometry_provenance,
                self.viewing_distance_provenance,
            )
        ):
            return None
        return self.px_per_degree

    @property
    def canvas(self) -> tuple[int, int]:
        """``(width, height)`` — the shape the figure builders take."""
        return (int(self.canvas_width), int(self.canvas_height))

    def stimulus_font_px(self, font_pt: float) -> float | None:
        """Convert a point size through this setup's DPI, or ``None`` if skipped."""
        dpi = self.dpi
        if dpi is None:
            return None
        try:
            return font_pt_to_px(font_pt, dpi)
        except ValueError:
            return None

    def is_answered(self) -> bool:
        """Every group carries a real provenance (the wizard's Add-dataset gate)."""
        return all(isinstance(p, Provenance) for p in self.provenance.values())

    # -- serialization ---------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """JSON-able form written to the stored dataset payload, the saved-setup
        JSON, the recovery-cache manifest, and bulk export's ``plot_config.json``."""
        return {
            "canvas_width": int(self.canvas_width),
            "canvas_height": int(self.canvas_height),
            "monitor_width_mm": float(self.monitor_width_mm),
            "viewing_distance_mm": float(self.viewing_distance_mm),
            "viewing_distance_provenance": self.viewing_distance_provenance,
            "base_font_size": int(self.base_font_size),
            "font_family": str(self.font_family),
            "line_spacing": float(self.line_spacing),
            "scale_text_to_boxes": bool(self.scale_text_to_boxes),
            **{
                name: color
                for name in ("text_color", "background_color")
                if (color := getattr(self, name)) is not None
            },
            "provenance": {g: str(p) for g, p in self.provenance.items()},
        }

    @classmethod
    def from_dict(
        cls,
        payload: Mapping[str, Any] | None,
        *,
        fallback: SetupSnapshot | None = None,
    ) -> SetupSnapshot:
        """Read a snapshot back, degrading rather than raising.

        ``fallback`` is required by the read path on purpose: an older stored
        dataset or recovery cache has no snapshot at all, and a corpus that
        cannot state its geometry must still open. Anything
        unparseable falls back field by field, so one bad number does not
        discard a whole valid setup.
        """
        base = fallback if fallback is not None else cls()
        if not isinstance(payload, Mapping):
            return base

        raw_prov = payload.get("provenance")
        prov = dict(base.provenance)
        if isinstance(raw_prov, Mapping):
            for group in SETUP_GROUPS:
                parsed = _coerce_provenance(raw_prov.get(group))
                if parsed is not None:
                    prov[group] = parsed

        scale = payload.get("scale_text_to_boxes")
        screen_width = _positive_number(payload, "canvas_width", None, int)
        if (
            screen_width is None
            and isinstance(raw_prov, Mapping)
            and raw_prov.get("screen") == Provenance.MEASURED
        ):
            prov["screen"] = Provenance.ASSUMED
        width = _positive_number(payload, "monitor_width_mm", None, float)
        distance = _positive_number(payload, "viewing_distance_mm", None, float)
        if (
            width is None
            and isinstance(raw_prov, Mapping)
            and raw_prov.get("geometry") == Provenance.MEASURED
        ):
            prov["geometry"] = Provenance.ASSUMED
        distance_source = _coerce_provenance(payload.get("viewing_distance_provenance"))
        if distance is None:
            distance_source = (
                Provenance.ASSUMED if payload else base.viewing_distance_provenance
            )
        text_color = _hex_color(payload.get("text_color"))
        background_color = _hex_color(payload.get("background_color"))
        if text_color is None or background_color is None:
            text_color, background_color = base.text_color, base.background_color
        return cls(
            canvas_width=screen_width or base.canvas_width,
            canvas_height=_positive_number(
                payload, "canvas_height", base.canvas_height, int
            ),
            monitor_width_mm=width or base.monitor_width_mm,
            viewing_distance_mm=distance or base.viewing_distance_mm,
            viewing_distance_provenance=distance_source,
            base_font_size=_positive_number(
                payload, "base_font_size", base.base_font_size, int
            ),
            font_family=str(payload.get("font_family") or base.font_family),
            line_spacing=_positive_number(
                payload, "line_spacing", base.line_spacing, float
            ),
            scale_text_to_boxes=(
                bool(scale) if isinstance(scale, bool) else base.scale_text_to_boxes
            ),
            text_color=text_color,
            background_color=background_color,
            screen_provenance=prov["screen"],
            geometry_provenance=prov["geometry"],
            text_provenance=prov["text"],
        )


def _positive_number(
    payload: Mapping[str, Any], key: str, current: _Kept, cast: Callable[[Any], _Number]
) -> _Number | _Kept:
    """``payload[key]`` as a finite positive number, else ``current``."""
    try:
        value = payload[key]
    except (KeyError, TypeError):
        return current
    if value is None or isinstance(value, bool):
        return current
    try:
        number = cast(value)
        return number if math.isfinite(number) and number > 0 else current
    except (TypeError, ValueError, OverflowError):
        return current


def _coerce_provenance(value: object) -> Provenance | None:
    """A ``Provenance`` from a wire string, or ``None`` when unrecognised."""
    if isinstance(value, Provenance):
        return value
    if not isinstance(value, str):
        return None
    try:
        return Provenance(value.strip().lower())
    except ValueError:
        return None


class IncomparableScreensError(ValueError):
    """An overlay was asked of two readings recorded on different screens.

    Raised by `api.compare_scanpaths`, which draws nothing rather than switch
    layout behind a script's back, and by `api.animate_scanpath` for a
    co-animation of two datasets, which is an overlay on one clock.
    ``reason`` is `setups_comparable`'s surface-neutral sentence, so a caller
    can word the way out in its own terms — `render` names ``--compare-layout``
    rather than echo the Python keyword.
    """

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.reason = reason


#: Provenance values that mean "we know what screen this was" — the corpus said
#: so, or it was inferred from the data. `ASSUMED` is excluded on purpose: it
#: means a named default was taken, and two datasets that both defaulted are two
#: unknowns rather than a known-equal.
_REAL_SCREEN_PROVENANCE = frozenset({Provenance.MEASURED, Provenance.ESTIMATED})


def setups_comparable(a: SetupSnapshot, b: SetupSnapshot) -> tuple[bool, str]:
    """Whether two datasets' readings can share one set of pixel coordinates.

    Compare mode's **overlay** layout pools both trials into one axis range, so
    it is only meaningful when a pixel means the same thing on both sides.

    Returns ``(allowed, note)``:

    * ``(False, reason)`` — the canvases differ. The overlay is refused, and
      ``reason`` says why.
    * ``(True, caution)`` — the canvases match, but at least one side never
      *recorded* its screen (`screen_provenance` outside
      ``_REAL_SCREEN_PROVENANCE``), so the match may be a coincidence of
      defaults. The overlay is drawn and ``caution`` is surfaced beside it.
    * ``(True, "")`` — the canvases match and both sides know their screen.

    ``note`` is a complete user-facing sentence in both non-empty cases, and the
    app, the CLI, :func:`api.compare_scanpaths` and :func:`api.animate_scanpath`
    all quote it whole, so the explanation cannot drift across surfaces. A
    refusal says only *why*: what happens next differs by surface — the app
    falls back to side by side, the API raises :class:`IncomparableScreensError`,
    ``render`` exits naming its own flag — so each caller appends that itself
    (a reason ending "so they are shown side by side instead" would be false
    on two of the three).

    **Only the canvas is a hard gate.** An unrecorded screen warns rather than
    refuses. Two OneStop regimes, for instance, are both 2560x1440 and both
    report ``ASSUMED`` because the corpus does not record a screen; refusing
    there would block precisely the comparison the feature exists for. A
    caution is the honest middle: the app cannot *prove* the two displays
    matched, but the user usually can, and a matching canvas is real evidence
    rather than none.

    **Physical geometry is deliberately not consulted.** Nothing in the overlay
    path converts to degrees — this is a gate, not a rescaling — so
    ``monitor_width_mm`` and ``viewing_distance_mm`` are never read, and
    requiring them to match would gate the feature on quantities it does not use.
    It would also make it inert: every built-in corpus hard-codes
    ``geometry: ASSUMED``, and only the wizard's "I know my monitor" branch ever
    reaches ``MEASURED``.

    The residual cost is real and is disclosed rather than hidden: two corpora at
    1920x1080 on a 24-inch and a 32-inch monitor compare equal here, with only
    the caution to say so. The figure claims nothing but pixel positions, and its
    caption names both screens.
    """
    if a.canvas != b.canvas:
        return False, (
            f"These trials were recorded on different screens "
            f"({a.canvas_width}×{a.canvas_height} and "
            f"{b.canvas_width}×{b.canvas_height} px), so their positions can't "
            f"share axes."
        )
    unknown = [
        name
        for name, snapshot in (("A", a), ("B", b))
        if snapshot.screen_provenance not in _REAL_SCREEN_PROVENANCE
    ]
    if unknown:
        subject = (
            "Neither dataset records"
            if len(unknown) == 2
            else f"Scanpath {unknown[0]}'s dataset does not record"
        )
        return True, (
            f"{subject} its screen, so the matching "
            f"{a.canvas_width}×{a.canvas_height} canvas may be a default. Check "
            f"that both were shown on the same display before comparing "
            f"positions in the overlay."
        )
    return True, ""


def format_provenance_param(snapshot: SetupSnapshot) -> str:
    """The compact ``setup_prov`` share value, e.g.
    ``screen:assumed,geom:skipped,text:measured``.

    Provenance is metadata *about* settings rather than a setting, so it travels
    only far enough to stop a recipient being misled about numbers they did not
    choose — it changes no figure and takes no input.
    """
    return ",".join(
        f"{_GROUP_WIRE_NAMES[group]}:{snapshot.provenance[group]}"
        for group in SETUP_GROUPS
    )


def parse_provenance_param(value: str | None) -> dict[str, Provenance]:
    """Parse ``setup_prov`` into ``{group: Provenance}``.

    Tolerant by contract — it reads a URL a stranger may have edited: unknown
    group names and unknown provenance words are dropped rather than raising, so
    a mangled param degrades to "no badges" instead of breaking the link.
    """
    out: dict[str, Provenance] = {}
    if not value or not isinstance(value, str):
        return out
    for chunk in value.split(","):
        name, _, raw = chunk.partition(":")
        group = _WIRE_NAME_GROUPS.get(name.strip().lower())
        if group is None:
            continue
        parsed = _coerce_provenance(raw)
        if parsed is not None:
            out[group] = parsed
    return out
