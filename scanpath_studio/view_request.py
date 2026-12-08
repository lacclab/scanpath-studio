"""A request to draw one or two readings, shared by the app, API and CLI."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

from .figure_mode import Mode

# Published spellings that differ from the figure builders' option names.
# The app applies either spelling to the same control.
LINK_ALIASES = {
    "snap_fixations": "fixation_snap_to_line",
    "snap_position": "fixation_snap_position",
    "coordinate_grid": "show_coordinate_grid",
    "reverse_x": "reverse_x_axis",
    "reverse_y": "reverse_y_axis",
    "show_labels": "show_word_labels",
    "anim_autoplay": "autoplay",
    "anim_grow_fixations": "grow_fixations",
    "anim_fade_fixations": "fade_fixations",
    "anim_grow_start": "grow_start",
    "anim_fade_opacity": "fade_opacity",
    "stimulus_image_opacity": "background_image_opacity",
    "heatmap_color_range": "heatmap_range",
    "fix_range": "fix_index_range",
    "cmp_b_fix_range": "fix_index_range_b",
}
_LEGACY_LINK_NAMES = {name: old for old, name in LINK_ALIASES.items()}


def encode_link(params: Mapping[str, str]) -> str:
    """Encode a Share or script link in the current vocabulary."""
    return urlencode(
        {**{LINK_ALIASES.get(k, k): v for k, v in params.items()}, "v": "2"}
    )


def link_params(query: Mapping[str, str]) -> Mapping[str, str]:
    """Read released links as written and resolve current names for the app."""
    if query.get("v") != "2":
        return query
    params = dict(query)
    for name, old in _LEGACY_LINK_NAMES.items():
        if name in params:
            params[old] = params.pop(name)
    return params


@dataclass(frozen=True)
class CompareTarget:
    """Scanpath B, when the figure on screen is a comparison."""

    participant: str = ""
    trial: str = ""
    layout: str = "overlay"
    compare_stimulus: str = "both"
    dataset: str = ""
    #: The two trace labels the figure was actually built with —
    #: `friendly_trial_label`'s output, or the `cmp{idx}_label_pattern`
    #: override. They ride here rather than in ``ViewRequest.settings`` because
    #: `compare_scanpaths` takes them as a named `labels=` parameter, so
    #: `api._COMPARISON_FIGURE_PARAMS` subtracts them and the
    #: `_amend_snippet_settings` merge structurally cannot see them — the same
    #: reason `layout` and `compare_stimulus` are fields here.
    labels: tuple[str, str] | None = None
    #: Only beside a ``dataset``: B's own screen, when it is known
    #: (``setup_b=`` / ``--compare-canvas``), and the table paths B was read
    #: from, when there are any to name (``render --print-code`` has them; the
    #: app's uploads and corpora do not, so the snippet writes placeholders).
    canvas: tuple[int, int] | None = None
    words: tuple[str, ...] = ()
    fixations: tuple[str, ...] = ()
    #: B's own screen of a multipart trial (``screen_b=`` / ``--compare-screen``),
    #: picked in B's trial independently of A's. ``None``: B is single-screen.
    screen: str | None = None
    #: Only beside a ``dataset``: B's own raw gaze. ``None`` when B has
    #: none; the paths it was read from (``render --print-code``), or ``()``
    #: when it has samples but no path to name (an upload — a placeholder).
    raw_gaze: tuple[str, ...] | None = None
    #: Whether A's own dataset has raw gaze to load. ``False`` only
    #: when B's dataset alone brings samples, so the recipe loads B's and not a
    #: placeholder for A's.
    primary_raw_gaze: bool = True
    #: Only beside a ``dataset``: the column mapping each of B's tables was
    #: loaded with, under ``word_schema`` / ``fix_schema`` / ``raw_gaze_schema``
    #: (in its own files' column names), so the recipe reads B's files as the app
    #: did. Empty when B's columns were auto-detected.
    schemas: Mapping[str, dict[str, object]] = field(default_factory=dict)
    #: Only beside a ``dataset``: what adding B's dataset did that loading its
    #: files with ``schemas`` does not repeat (`upload_caveats`), said of "this
    #: dataset"; the snippet's notes name it as B's.
    caveats: tuple[str, ...] = ()


@dataclass(frozen=True)
class ViewRequest:
    """Everything a snippet needs about the figure that is on screen.

    ``settings`` is the ``tabs._build_figure_settings`` dict — the same mapping
    the builders consume — so the snippet is a serializer over the figure's own
    input rather than a second reading of the widgets.
    """

    mode: Mode = Mode.STATIC
    settings: dict[str, Any] = field(default_factory=dict)
    participant: str = ""
    trial: str = ""
    screen: str | None = None
    canvas: tuple[int, int] | None = None
    base_font_size: int = 16
    font_family: str = ""
    #: The stimulus font the reading's data declares, which the builders draw
    #: when no ``font_family`` is named.
    declared_font_family: str | None = None
    #: The font was named by the caller (``figure_code``, ``render
    #: --font-family``), so it is written even where it is the default.
    font_named: bool = False
    title: str = ""
    caption: str = ""
    fix_index_range: tuple[int, int] | None = None
    #: Scanpath B's own window (``compare_scanpaths`` /
    #: ``animate_scanpath``'s ``fix_index_range_b``); only beside a ``compare``.
    fix_index_range_b: tuple[int, int] | None = None
    illustration_label: str = "auto"
    drift_correction: str | None = None
    drift_connectors: bool = False
    playback_speed: float = 1.0
    autoplay: bool = True
    compare: CompareTarget | None = None
    #: Each reading's own stimulus page as the app resolved it,
    #: ``(path, (width, height), (x0, y0))`` under the image slot it would fill:
    #: ``""`` (``background_image``) and ``"_b"`` (a split comparison's B). A
    #: page drawn exactly there is written as ``show_stimulus_image=True``
    #: rather than as a path, which the reader's own data finds again.
    own_pages: dict[str, tuple[Any, ...]] = field(default_factory=dict)
    #: The rendered replay's length determines whether Export offers a frame cap.
    replay_frames: int = 0

    @property
    def second_ids(self) -> tuple[str, str]:
        """The second reading as named by the caller, with placeholders for missing IDs."""
        target = self.compare or CompareTarget()
        return target.participant or "PARTICIPANT_B", target.trial or "TRIAL_B"

    @property
    def names_screen_b(self) -> bool:
        """Whether the recipe names B's screen: only beside a B it draws."""
        return (
            self.mode.compares
            and self.compare is not None
            and bool(self.compare.screen)
        )

    def call_arguments(self, *, explicit: bool) -> list[tuple[str, object]]:
        """The named (non-figure-keyword) arguments the API call carries.

        These are parameters of ``plot_scanpath`` / ``animate_scanpath`` /
        ``compare_scanpaths`` rather than loose figure keywords, so they are written
        by hand rather than diffed — each one is emitted only when it is doing
        something, which is the same "only the non-defaults" rule by another route.
        """
        out: list[tuple[str, object]] = []
        # Each scanpath of a comparison or co-animation names its own screen, as the
        # app's two screen navigators pick them.
        if self.screen:
            out.append(("screen", str(self.screen)))
        if self.names_screen_b and self.compare is not None:
            out.append(("screen_b", str(self.compare.screen)))
        if self.canvas:
            out.append(("canvas_size", (int(self.canvas[0]), int(self.canvas[1]))))
        if explicit or self.base_font_size != 16:
            out.append(("base_font_size", int(self.base_font_size)))
        if self.font_family and (explicit or self.non_default_font):
            out.append(("font_family", str(self.font_family)))
        out.extend(self._replay_or_alignment_arguments(explicit=explicit))
        if self.fix_index_range:
            lo, hi = self.fix_index_range
            out.append(("fix_index_range", (int(lo), int(hi))))
        # B's own window, on both builders that draw a B.
        if self.fix_index_range_b and self.mode.compares and self.compare is not None:
            lo, hi = self.fix_index_range_b
            out.append(("fix_index_range_b", (int(lo), int(hi))))
        # The disclosure is a rail choice, not a derived value: `illustration_reasons`
        # (what the app resolved it to) is in `_DERIVED_SETTINGS`, so without the
        # *label mode* the snippet would silently re-derive at "auto" and disagree
        # with the figure on screen.
        if explicit or str(self.illustration_label).lower() != "auto":
            out.append(("illustration_label", str(self.illustration_label).lower()))
        out.extend(
            (name, str(text))
            for name, text in (("title", self.title), ("caption", self.caption))
            if text
        )
        return out

    def _replay_or_alignment_arguments(
        self, *, explicit: bool
    ) -> list[tuple[str, object]]:
        out: list[tuple[str, object]] = []
        if self.mode.animates:
            if explicit or self.playback_speed != 1.0:
                out.append(("playback_speed", float(self.playback_speed)))
            if explicit or not self.autoplay:
                out.append(("autoplay", bool(self.autoplay)))
        elif self.drift_correction:
            # The rail's own spelling is Title-case ("Warp"). `plot_scanpath`
            # lowercases internally but `compare_scanpaths` hands the string
            # straight to `alignment.correct`, so an un-lowered snippet *raises*
            # there. The CLI validator lowercases too — match it.
            out.append(("drift_correction", str(self.drift_correction).lower()))
            # Connectors are the static builder's alone (the original→corrected
            # layer has no comparison equivalent), so `compare_scanpaths` takes
            # no such keyword — see RENDER_PATHS.md.
            if self.drift_connectors and self.mode is Mode.STATIC:
                out.append(("drift_connectors", True))
        return out

    @property
    def non_default_font(self) -> bool:
        """Whether the figure's font differs from what the builders draw unnamed:
        the data's declared stimulus font, else the generic monospace."""
        from .constants import FONT_FAMILY

        if self.font_named:
            return True
        return str(self.font_family) != (self.declared_font_family or FONT_FAMILY)
