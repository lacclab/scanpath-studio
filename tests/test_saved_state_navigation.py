"""Visiting the app's views leaves every saved setting as it was.

`test_widget_value_sync` reads the source for native widgets bound to a saved
key, but a key computed at run time, a panel drawn only on one view and a
choice an export reads are seen only by running the app. This opens a link,
moves every linked setting off its default (through the link where it can,
otherwise through the setting's own rail control, as a static figure, a
comparison and a replay), and then visits, in both layouts:

- the Scanpath view with every rail menu open, in each of those modes;
- every Scanpath subtab the layout offers;
- every Corpus Analysis section;
- every Data page section and every panel of the current dataset.

Each run must land where it asked, and each part must draw a page of its own
(a Corpus section or a dataset panel, one with a chart, table, metric or
download). No
rendered keyed element other than a plain container may hold a saved key. After every stop the saved settings and the selected reading still hold
the values they had once every setting was moved.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import partial
from typing import Any, TypeAlias
from urllib.parse import parse_qs, urlencode

import pytest

from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY
from scanpath_studio.figures.figure_fields import FIELDS, Choice, Color
from scanpath_studio.figures.figure_style import PALETTES
from scanpath_studio.figures.settings_kinds import (
    LINK_FIELDS,
    WireType,
    sanitize_session_value,
)
from scanpath_studio.shared import session_keys
from scanpath_studio.shared.constants import (
    DATA_CURRENT,
    DATA_INSPECTION_KEY,
    DATA_LIBRARY,
    DATA_STORAGE,
    DATA_WORKSPACE_KEY,
    VIEW_CORPUS,
    VIEW_DATA,
    VIEW_SCANPATH,
    data_checks_enabled,
    drift_correction_enabled,
    sentence_analysis_enabled,
)
from scanpath_studio.shared.session_keys import (
    CORPUS_GROUP_BY,
    CORPUS_SUBTAB,
    CorpusSection,
)
from scanpath_studio.ui import controls, tabs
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

#: What a run drew: how many elements of each kind and key.
_Page: TypeAlias = tuple[tuple[tuple[str, str], int], ...]

pytestmark = pytest.mark.timeout(300)

#: Linked settings whose control the demo reading never draws: no numeric
#: colour column, and hover measures listed only for a dataset's own words.
_LINK_ONLY = {
    "fixation_colorscale": "Viridis",
    "heatmap_colorscale": "Viridis",
    "word_hover_measure": "first_fixation_duration_ms",
}

#: Legend placements whose rows no figure of the demo reading draws, written
#: as a restored design writes them.
_UNDRAWN_LEGEND_ROWS = {
    "global_legend_highlight_arrangement": "stacked",
    "global_legend_size_key_arrangement": "stacked",
    "global_legend_size_key_position": "top-right-inside",
    "global_legend_size_key_size": 14,
}

#: The tags highlighted among the words, drawn only for *Tagged words*.
_UNDRAWN_TAGS = {"global_highlight_tags": ["Review"]}

#: One flagged and tagged fixation, which the rules on those wait for.
_ANNOTATIONS = {
    ("reader", "trial"): {
        "star": False,
        "tags": [],
        "note": "",
        "fixations": [
            {"fixation_id": "1", "eye": None, "flagged": True, "tags": ["Review"]}
        ],
    }
}

#: The figure modes the rail draws its menus for.
_MODES = (
    {"single_compare_toggle": False, "single_animate": False},
    {"single_compare_toggle": True, "single_animate": False},
    {"single_compare_toggle": False, "single_animate": True},
)

#: The keys the visits themselves change, so they are left out of the
#: comparison made after each stop.
_NAVIGATION_KEYS = frozenset(
    {
        NAV_KEY,
        SUBTAB_KEY,
        CORPUS_SUBTAB,
        CORPUS_GROUP_BY,
        DATA_WORKSPACE_KEY,
        DATA_INSPECTION_KEY,
    }
)


def _off_default(option, state_key: str, default) -> str | None:
    """A link value for ``option`` other than the app's default, one the
    link's own parser accepts."""
    match option:
        case Choice(values=values):
            parse = partial(sanitize_session_value, state_key)
            for value in reversed(values):
                if value.casefold() == str(default).casefold():
                    continue
                try:
                    parse(value)
                except ValueError:
                    continue
                return value
        case Color():
            return "#1f6f8b" if str(default).lower() != "#1f6f8b" else "#8b1f3a"
    return None


def _flipped_switches() -> dict[str, Any]:
    """The maximal link's switches: most hide a layer, which disables its
    controls, so they are flipped only once those controls have been edited."""
    state = maximal_link_state()
    return {key: state[key] for key in session_keys.SHARE_TOGGLE_PARAMS.values()}


def _link() -> dict[str, str]:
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
            default = defaults.get(link.state_key)
            value = _off_default(options[link.name], link.state_key, default)
            if value is not None:
                params[link.released] = value
    params["palette"] = next(p for p in PALETTES if p != defaults["global_palette"])
    params.update(_LINK_ONLY)
    return params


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


def _restored(at) -> dict[str, Any]:
    keys = saved_keys() | set(SELECTION_KEYS)
    return snapshot(
        {key: at.session_state[key] for key in keys if key in at.session_state}
    )


def _page(at) -> _Page:
    drawn = Counter(
        (type(node).__name__, str(getattr(node, "key", None)))
        for node, _ in page_nodes(at._tree)
    )
    return tuple(sorted(drawn.items()))


#: Elements only a section's own content draws, never the page around it.
_RESULTS = frozenset({"plotly_chart", "dataframe", "metric", "download_button"})


def _draws_results(at) -> bool:
    return any(
        getattr(node, "type", None) in _RESULTS for node, _ in page_nodes(at._tree)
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
        case "Multiselect" if widget.options:
            widget.set_value(list(widget.options)[:1])
        case "ColorPicker":
            widget.set_value("#8b1f3a" if widget.value == "#1f6f8b" else "#1f6f8b")
        case "TextInput":
            widget.set_value(f"{widget.value or 'Reading'} {{trial}}")
        case "NumberInput" if widget.value is None:
            widget.set_value(14)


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
        simple=ui == "essentials", line_assignment=drift_correction_enabled()
    )
    sections = [
        s
        for s in CorpusSection
        if s is not CorpusSection.PER_SENTENCE or sentence_analysis_enabled()
    ]
    corpus: list[dict[str, str]] = [
        {CORPUS_SUBTAB: CorpusSection.OVERVIEW, CORPUS_GROUP_BY: summary}
        for summary in ("Text", "Participant")
    ]
    corpus += [
        {CORPUS_SUBTAB: section}
        for section in sections
        if section is not CorpusSection.OVERVIEW
    ]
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
        *(_Stop(" / ".join(picks.values()), VIEW_CORPUS, picks) for picks in corpus),
        *(_Stop(" / ".join(picks.values()), VIEW_DATA, picks) for picks in data),
    ]
    return [
        *(_Stop(subtab, VIEW_SCANPATH, {SUBTAB_KEY: subtab}) for subtab in subtabs),
        *(stop for stop in twice for _ in range(2)),
    ]


@dataclass
class _Visit:
    """One session, checked on every run for keyed elements on saved keys."""

    at: Any
    bound: dict[str, set[str]] = field(default_factory=dict)
    pages: dict[tuple[str, str], _Page] = field(default_factory=dict)

    def run(self, step: str, **landed: object) -> None:
        self.at.run()
        assert not self.at.exception, f"{step}: {self.at.exception}"
        for key, value in landed.items():
            assert self.at.session_state[key] == value, f"{step}: {key} != {value!r}"
        if keys := _keyed_on_saved_keys(self.at):
            self.bound[step] = keys

    def go(self, stop: _Stop) -> None:
        if stop.view == VIEW_DATA:
            pin_data_view(self.at, section=stop.picks[DATA_WORKSPACE_KEY])
        else:
            pin_view(self.at, stop.view)
        for key, value in stop.picks.items():
            self.at.session_state[key] = value
        self.run(stop.name, **{NAV_KEY: stop.view, **stop.picks})
        self.pages[stop.view, stop.name] = _page(self.at)
        if {CORPUS_SUBTAB, DATA_INSPECTION_KEY} & set(stop.picks):
            assert _draws_results(self.at), f"{stop.name}: drew no results"

    def edit_in_each_mode(self) -> None:
        """Open every menu as a static figure, a comparison and a replay, and
        edit each linked setting still at its default through its control."""
        at = self.at
        for state in _MODES:
            for key, value in state.items():
                at.session_state[key] = value
            self.run(f"Scanpath {state}", **state)
            assert _open_every_menu(at) > 8
            self.run(f"Scanpath {state}, menus open", **state)
            for attempt in range(2):
                unmoved = _at_default(at)
                owners = editor_owners(at)
                for widget in _editable(at):
                    if owners.get(widget.key, widget.key) in unmoved:
                        _move(widget)
                self.run(f"Scanpath {state}, edited {attempt}", **state)
                _open_every_menu(at)
                self.run(f"Scanpath {state}, menus reopened {attempt}", **state)


def _editable(at) -> list[Any]:
    """The live controls ``_move`` knows how to edit."""
    kinds = ("selectbox", "radio", "multiselect", "color_picker", "text_input")
    widgets = [w for kind in (*kinds, "number_input") for w in getattr(at, kind)]
    return [w for w in widgets if not w.disabled]


def _open_at_link(ui: str) -> _Visit:
    """The app opened at the probe's link, then every setting moved off its
    default, then the maximal link's switches flipped."""
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["ui"] = ui
    at.session_state[ANNOTATIONS_STATE_KEY] = _ANNOTATIONS
    for key, value in parse_qs(urlencode(_link())).items():
        at.query_params[key] = value[0]
    visit = _Visit(at)
    visit.run("opened")
    ignored = [w.value for w in at.warning if "Ignored the link's" in str(w.value)]
    assert not ignored, ignored
    visit.edit_in_each_mode()
    for key, value in {
        **_MODES[0],
        **_UNDRAWN_LEGEND_ROWS,
        **_UNDRAWN_TAGS,
        **_flipped_switches(),
    }.items():
        at.session_state[key] = value
    visit.run("switches flipped")
    unmoved = _at_default(at)
    assert not unmoved, f"Linked settings still at their default: {sorted(unmoved)}"
    return visit


def _same(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> list[str]:
    return differences(
        {k: v for k, v in expected.items() if k not in _NAVIGATION_KEYS},
        {k: v for k, v in actual.items() if k not in _NAVIGATION_KEYS},
    )


@pytest.mark.parametrize("ui", ["full", "essentials"])
def test_visiting_every_view_keeps_the_settings_a_link_restored(ui):
    visit = _open_at_link(ui)
    at = visit.at
    moved = _restored(at)
    for state in _MODES:
        for key, value in state.items():
            at.session_state[key] = value
        visit.run(f"Scanpath {state}", **state)
        assert _open_every_menu(at) > 8
        visit.run(f"Scanpath {state}, menus open", **state)
    for key in _MODES[0]:
        at.session_state[key] = moved[key]
    for stop in _itinerary(ui):
        visit.go(stop)
        assert not (changed := _same(moved, _restored(at))), (stop.name, changed)
    pin_view(at, VIEW_SCANPATH)
    visit.run(VIEW_SCANPATH, **{NAV_KEY: VIEW_SCANPATH})

    assert not visit.bound, f"Keyed elements holding saved keys: {visit.bound}"
    for view in (VIEW_SCANPATH, VIEW_CORPUS, VIEW_DATA):
        pages = [page for (seen, _), page in visit.pages.items() if seen == view]
        assert len(set(pages)) == len(pages), f"{view}: two parts drew the same page"
    assert not (changed := _same(moved, _restored(at))), changed
