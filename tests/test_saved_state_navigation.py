"""Visiting the app's views leaves every saved setting as it was.

`test_widget_value_sync` reads the source for native widgets bound to a saved
key, but a key computed at run time, a panel drawn only on one view and a
choice an export reads are seen only by running the app. This opens a link
that moves every linkable setting it can off its default, then visits, in both
layouts:

- the Scanpath view with every rail menu open, as a static figure, a
  comparison and a replay;
- every Scanpath subtab the layout offers;
- every Corpus Analysis section;
- every Data page section and every panel of the current dataset.

On each run no rendered keyed element other than a plain container may hold a
saved key, and each run must land where it asked. At the end every saved
setting and the selected reading still hold the values the link restored.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs

import pytest

from scanpath_studio import controls, session_keys, tabs
from scanpath_studio.constants import (
    _VIEW_CORPUS,
    _VIEW_DATA,
    _VIEW_SCANPATH,
    DATA_CURRENT,
    DATA_INSPECTION_KEY,
    DATA_LIBRARY,
    DATA_STORAGE,
    DATA_WORKSPACE_KEY,
    PALETTES,
    data_checks_enabled,
    drift_correction_enabled,
    sentence_analysis_enabled,
)
from scanpath_studio.figure_fields import FIELDS, Choice, Color
from scanpath_studio.link_fields import LINK_FIELDS, WireType
from scanpath_studio.session_keys import CORPUS_SUBTAB, CorpusSection
from tests.conftest import (
    APP_SCRIPT,
    NAV_KEY,
    SUBTAB_KEY,
    editor_owners,
    page_nodes,
    pin_data_view,
    pin_view,
    saved_keys,
)
from tests.wire_golden import (
    SELECTION_KEYS,
    differences,
    maximal_link_state,
    snapshot,
    write_link,
)

streamlit_testing = pytest.importorskip("streamlit.testing.v1")

pytestmark = pytest.mark.timeout(300)

#: Linked settings whose controls the demo reading never makes live: no
#: blinks, no numeric colour column, drift correction on its own subtab.
_DEMO_UNREACHABLE = {
    "align_algorithm": "Warp",
    "fixation_colorscale": "Viridis",
    "heatmap_colorscale": "Viridis",
    "fixclass_blink_mode": "Highlight",
    "fixclass_blink_symbol": "circle",
    "fixclass_blink_color": "#1f6f8b",
    "word_hover_measure": "first_fixation_duration_ms",
}

#: Legend placements a link carries in one composite parameter, for legends
#: the static demo figure does not draw: written as a restored design does.
_LEGEND_PLACEMENTS = {
    **{
        f"global_legend_{kind}_{part}": value
        for kind in ("colors", "compare", "highlight", "saccades", "size_key")
        for part, value in (
            ("position", "top-right-inside"),
            ("arrangement", "stacked"),
        )
    },
    **{
        f"global_legend_{kind}_size": 14
        for kind in ("colors", "compare", "highlight", "saccades", "size_key")
    },
}

#: Scanpath B's switches, drawn by both comparison and replay.
_MODES = (
    {"single_compare_toggle": False, "single_animate": False},
    {"single_compare_toggle": True, "single_animate": False},
    {"single_compare_toggle": False, "single_animate": True},
)


def _off_default(option, default) -> str | None:
    """A link value for ``option`` other than the app's default, if it has one."""
    match option:
        case Choice(values=values):
            others = [v for v in values if v.casefold() != str(default).casefold()]
            return others[-1] if others else None
        case Color():
            return "#1f6f8b" if str(default).lower() != "#1f6f8b" else "#8b1f3a"
    return None


def _flipped_switches() -> dict:
    """The maximal link's switches: most hide a layer, which disables its
    controls, so they are flipped only once those controls have been edited."""
    state = maximal_link_state()
    return {key: state[key] for key in session_keys.SHARE_TOGGLE_PARAMS.values()}


def _link() -> str:
    """The maximal link with every switch on, so every layer's controls are
    live, plus a non-default value for each choice and colour the figure
    options name."""
    defaults = controls._VIZ_WIDGET_DEFAULTS
    state = maximal_link_state()
    for key in _flipped_switches():
        state[key] = True
    query = parse_qs(write_link(state), keep_blank_values=True)
    params = {key: values[0] for key, values in query.items()}
    options = {option.name: option for option in FIELDS}
    for link in LINK_FIELDS:
        if link.kind is WireType.VALUE and link.name in options:
            value = _off_default(options[link.name], defaults.get(link.state_key))
            if value is not None:
                params[link.released] = value
    params["palette"] = next(p for p in PALETTES if p != defaults["global_palette"])
    params.update(_DEMO_UNREACHABLE)
    return "&".join(f"{key}={value}" for key, value in params.items())


def _keyed_on_saved_keys(at) -> set[str]:
    """Saved keys held by a rendered keyed element that is not a plain
    container (a widget, a keyed tab bar, a popover, a chart selection)."""
    saved = saved_keys()
    return {
        key
        for node, _ in page_nodes(at._tree)
        if (key := getattr(node, "key", None)) in saved
        and getattr(node, "type", None) != "flex_container"
    }


def _restored(at) -> dict:
    keys = saved_keys() | set(SELECTION_KEYS)
    return snapshot(
        {key: at.session_state[key] for key in keys if key in at.session_state}
    )


def _open_every_menu(at) -> int:
    menus = [
        key
        for node, _ in page_nodes(at._tree)
        if str(key := getattr(node, "key", None) or "").startswith("plot_menu_")
    ]
    for key in menus:
        at.session_state[key] = True
    return len(menus)


def _move(widget) -> None:
    """Edit one rail control to a value other than the one it shows."""
    match type(widget).__name__:
        case "Selectbox" | "Radio" if len(widget.options) > 1:
            widget.select_index(((widget.index or 0) + 1) % len(widget.options))
        case "Multiselect" if widget.value:
            widget.set_value(list(widget.value)[:1])
        case "ColorPicker":
            widget.set_value("#8b1f3a" if widget.value == "#1f6f8b" else "#1f6f8b")
        case "TextInput":
            widget.set_value(f"{widget.value or 'Reading'} {{trial}}")


def _edit_unmoved_settings(visit: _Visit) -> None:
    """Edit, through its own rail control, each linked setting the link could
    not move: a choice offered by its menu only, a colour, a text pattern."""
    at = visit.at
    for attempt in range(2):
        unmoved = _at_default(at)
        owners = editor_owners(at)
        for name in ("selectbox", "radio", "multiselect", "color_picker", "text_input"):
            for widget in getattr(at, name):
                if (
                    not widget.disabled
                    and owners.get(widget.key, widget.key) in unmoved
                ):
                    _move(widget)
        visit.run(f"edited {attempt}")
        _open_every_menu(at)
        visit.run(f"menus reopened {attempt}")


def _at_default(at) -> set[str]:
    defaults = controls._VIZ_WIDGET_DEFAULTS
    restored = _restored(at)
    return {
        key
        for key in session_keys.LINK_STATE_KEYS & set(defaults)
        if key in restored and restored[key] == snapshot({key: defaults[key]})[key]
    }


@dataclass(frozen=True)
class _Stop:
    """One place to visit: the view to pin, the keys that select a part of it,
    and the name to report it under."""

    name: str
    view: str
    picks: Mapping[str, str] = field(default_factory=dict)


def _itinerary(ui: str) -> list[_Stop]:
    """Every Scanpath subtab the layout offers, then every Corpus Analysis
    section and every Data page part, each of those twice: the first run
    prunes what it does not draw, the second is the one that would seed a
    default over the gap."""
    subtabs = tabs.subtab_labels_for(
        ui == "essentials", line_assignment=drift_correction_enabled()
    )
    sections = [s for s in CorpusSection if s is not CorpusSection.PER_SENTENCE]
    if sentence_analysis_enabled():
        sections.append(CorpusSection.PER_SENTENCE)
    panels = ["Overview", "Tables", "Annotations"]
    if data_checks_enabled():
        panels.append("Data checks")
    data = [
        *(
            {DATA_WORKSPACE_KEY: workspace}
            for workspace in (DATA_LIBRARY, DATA_STORAGE)
        ),
        *(
            {DATA_WORKSPACE_KEY: DATA_CURRENT, DATA_INSPECTION_KEY: panel}
            for panel in panels
        ),
    ]
    twice = [
        *(
            _Stop(section, _VIEW_CORPUS, {CORPUS_SUBTAB: section})
            for section in sections
        ),
        *(_Stop(" / ".join(picks.values()), _VIEW_DATA, picks) for picks in data),
    ]
    return [
        *(_Stop(subtab, _VIEW_SCANPATH, {SUBTAB_KEY: subtab}) for subtab in subtabs),
        *(stop for stop in twice for _ in range(2)),
        _Stop(_VIEW_SCANPATH, _VIEW_SCANPATH),
    ]


@dataclass
class _Visit:
    """One session, checked on every run for keyed elements on saved keys."""

    at: Any
    bound: dict[str, set[str]] = field(default_factory=dict)

    def run(self, step: str, **landed: str) -> None:
        self.at.run()
        assert not self.at.exception, f"{step}: {self.at.exception}"
        for key, value in landed.items():
            assert self.at.session_state[key] == value, f"{step}: {key} != {value!r}"
        if keys := _keyed_on_saved_keys(self.at):
            self.bound[step] = keys

    def go(self, stop: _Stop) -> None:
        if stop.view == _VIEW_DATA:
            pin_data_view(self.at, section=stop.picks[DATA_WORKSPACE_KEY])
        else:
            pin_view(self.at, stop.view)
        for key, value in stop.picks.items():
            self.at.session_state[key] = value
        self.run(stop.name, **{NAV_KEY: stop.view, **stop.picks})


def _open_at_link(ui: str) -> _Visit:
    """The app opened at the probe's link, every setting off its default."""
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["ui"] = ui
    for key, values in parse_qs(_link(), keep_blank_values=True).items():
        at.query_params[key] = values[0]
    visit = _Visit(at)
    visit.run("opened")
    _open_every_menu(at)
    visit.run("menus open")
    _edit_unmoved_settings(visit)
    for key, value in {**_LEGEND_PLACEMENTS, **_flipped_switches()}.items():
        at.session_state[key] = value
    visit.run("switches flipped")
    unmoved = _at_default(at)
    assert not unmoved, f"Linked settings still at their default: {sorted(unmoved)}"
    return visit


@pytest.mark.parametrize("ui", ["full", "essentials"])
def test_visiting_every_view_keeps_the_settings_a_link_restored(ui):
    visit = _open_at_link(ui)
    at = visit.at
    restored = _restored(at)
    for state in _MODES:
        for key, value in state.items():
            at.session_state[key] = value
        visit.run(f"Scanpath {state}")
        assert _open_every_menu(at) > 8
        visit.run(f"Scanpath {state}, menus open")
    for key in _MODES[0]:
        at.session_state[key] = restored[key]
    for stop in _itinerary(ui):
        visit.go(stop)

    assert not visit.bound, f"Keyed elements holding saved keys: {visit.bound}"
    assert not (changed := differences(restored, _restored(at))), changed
