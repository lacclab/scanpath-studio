"""What the share link, the settings-file reader and the code snippets make of
a fixed spread of seeded inputs.

Each case draws a random view: figure settings, session settings, a trial
selection with up to three compared readings, a mode. From it the case runs
``url_state._restore_plot_config`` on the settings file `build_plot_config`
writes for it (and on a copy with some fields made invalid),
``url_state._build_share_query`` on the session, ``url_state.apply_url_preset``
on the link that returns, and ``code_snippet.python_snippet`` /
``code_snippet.cli_snippet`` on the request, for every kind of source.

Without ``SCANPATH_SNAPSHOT`` the test checks that every case runs without
raising. With
it, each group of cases writes what it produced under that folder, so two
checkouts can be compared when a change only restructures these functions (see
``tests/element_tree.py``). Run both with the same ``PYTHONHASHSEED``.
"""

from __future__ import annotations

import copy
import json
import random
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qsl

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.figures import code_snippet as cs
from scanpath_studio.figures import figure_fields as ff
from scanpath_studio.figures.authoring import (
    DEFAULT_LAYOUT,
    default_events,
    layout_text,
)
from scanpath_studio.figures.compared_readings import ComparedReading
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.figure_style import (
    FIXATION_FLAG_CATEGORIES,
    FIXATION_FLAG_MARKERS,
    FIXATION_FLAG_MODES,
    LEGEND_ARRANGEMENTS,
    LEGEND_KINDS,
    SACCADE_CLASS_EDITABLE,
)
from scanpath_studio.figures.plot_config import build_plot_config
from scanpath_studio.figures.settings_kinds import (
    SETTINGS,
    Bounded,
    Choice,
    Color,
    DataField,
    Range,
    Text,
    Toggle,
    Window,
)
from scanpath_studio.figures.view_request import Comparison, ViewRequest
from scanpath_studio.shared.constants import AUTHOR_CHOICE, DEMO_CHOICE
from scanpath_studio.shared.session_keys import (
    MATCH_SHARE_STATE_KEY,
    MULTI_VIEW,
    MULTI_VIEW_OVERLAY,
)
from scanpath_studio.ui import url_state
from scanpath_studio.ui.trial_picker import build_combo_options
from tests.element_tree import write_snapshot

CASES = 160
#: A dataset's share id is a fresh uuid.
_SHARE_ID = re.compile(r"\b[0-9a-f]{32}\b")

_COLUMNS = ("duration_ms", "x", "y", "pass_index", "pupil")
_TEXTS = ("", "Title {participant_id}", "A {trials.font_size}", "Viridis", "x y")
_JUNK = (None, "", "zz", -5, 1e9, True, [], {}, [1, 2], ["a", "b"], "#12ab34", 0.5)

_FIXATIONS = pd.DataFrame(
    {
        "participant_id": ["p1", "p1", "p2"],
        "trial_id": ["t1", "t2", "t1"],
        "unique_trial_id": ["t1", "t2", "t1"],
        "paragraph_id": ["pA", "pB", "pA"],
        "x": [1.0, 2.0, 3.0],
        "y": [4.0, 5.0, 6.0],
        "duration_ms": [100, 200, 300],
        "pass_index": [1, 1, 2],
    }
)


def _hex(rng: random.Random) -> str:
    return f"#{rng.randrange(0x1000000):06x}"


def _number(rng: random.Random, bounds: object, *, integer: bool) -> float:
    lo, hi = bounds if isinstance(bounds, tuple) else (0.0, 50.0)
    value = rng.uniform(float(lo), float(hi))
    return round(value) if integer else round(value, 3)


def _pair(rng: random.Random, bounds: object, *, integer: bool) -> tuple[float, float]:
    lo, hi = sorted(_number(rng, bounds, integer=integer) for _ in range(2))
    return (lo, hi)


def _whole(bounds: object) -> bool:
    return isinstance(bounds, tuple) and all(isinstance(b, int) for b in bounds)


#: A value of each kind of figure option.
_FIGURE_VALUES: dict[type, Callable[[random.Random, Any], object]] = {
    ff.Switch: lambda rng, _option: rng.random() < 0.5,
    ff.Number: lambda rng, option: _number(rng, option.bounds, integer=option.integer),
    ff.Color: lambda rng, _option: rng.choice((_hex(rng), "", "red")),
    ff.Choice: lambda rng, option: rng.choice(option.values),
    ff.Column: lambda rng, _option: rng.choice(_COLUMNS),
    ff.Text: lambda rng, _option: rng.choice(_TEXTS),
    ff.Pair: lambda rng, option: _pair(rng, None, integer=option.integer),
    ff.Many: lambda rng, _option: rng.sample(_COLUMNS, rng.randrange(len(_COLUMNS))),
    ff.Composite: lambda rng, option: (
        _COMPOSITES[option.name](rng) if option.name in _COMPOSITES else _MISSING
    ),
}


def _figure_value(rng: random.Random, option: ff.Field) -> object:
    """A value of ``option``'s kind, or `_MISSING` for one the case leaves."""
    make = _FIGURE_VALUES.get(type(option))
    return _MISSING if make is None else make(rng, option)


_MISSING = object()


def _legend_layout(rng: random.Random) -> dict[str, Any]:
    kinds = rng.sample(LEGEND_KINDS, rng.randrange(len(LEGEND_KINDS) + 1))
    return {
        kind: {
            "position": rng.choice(("auto", "right-outside", "bottom-left-inside")),
            "arrangement": rng.choice(LEGEND_ARRANGEMENTS),
            "size": rng.choice((None, 9, 14)),
        }
        for kind in kinds
    }


def _fixation_flags(rng: random.Random) -> dict[str, Any]:
    return {
        cat: {
            "mode": rng.choice((*FIXATION_FLAG_MODES, "Nope")),
            "threshold_ms": rng.choice((None, 80, 600)),
            "symbol": rng.choice((*FIXATION_FLAG_MARKERS, "blob")),
            "color": rng.choice((None, "", "#aa0000", "red")),
        }
        for cat in rng.sample(
            list(FIXATION_FLAG_CATEGORIES), rng.randrange(len(FIXATION_FLAG_CATEGORIES))
        )
    }


def _style(rng: random.Random) -> dict[str, Any]:
    return {
        "fix_color": _hex(rng),
        "saccade_style": rng.choice(("solid", "dash")),
        "box_fill_color": rng.choice(("", _hex(rng))),
        "opacity": rng.choice((0.4, 1.0)),
    }


_COMPOSITES = {
    "legend_layout": _legend_layout,
    "fixation_flags": _fixation_flags,
    "saccade_class_colors": lambda rng: {
        cls: _hex(rng) for cls in rng.sample(SACCADE_CLASS_EDITABLE, 2)
    },
    "style_a": _style,
    "style_b": _style,
}


def _figure_settings(rng: random.Random, kind: str) -> dict[str, Any]:
    settings = dict(api.figure_options(kind))
    for option in ff.FIELDS:
        if option.name in settings and rng.random() < 0.35:
            value = _figure_value(rng, option)
            if value is not _MISSING:
                settings[option.name] = value
    return settings


def _window(rng: random.Random) -> tuple[int, int]:
    lo = rng.randrange(1, 30)
    return (lo, lo + rng.randrange(0, 30))


#: A value of each kind of setting.
_SETTING_VALUES: dict[type, Callable[[random.Random, Any], object]] = {
    Toggle: lambda rng, _setting: rng.random() < 0.5,
    Color: lambda rng, setting: (
        "" if setting.blank_ok and rng.random() < 0.2 else _hex(rng)
    ),
    Text: lambda rng, _setting: rng.choice(_TEXTS),
    DataField: lambda rng, _setting: rng.choice((*_COLUMNS, None)),
    Choice: lambda rng, setting: rng.choice(setting.options),
    Bounded: lambda rng, setting: _number(
        rng, setting.bounds, integer=_whole(setting.bounds)
    ),
    Range: lambda rng, setting: _pair(
        rng, setting.bounds, integer=_whole(setting.bounds)
    ),
    Window: lambda rng, _setting: _window(rng),
}


def _setting_value(rng: random.Random, setting: object) -> object:
    make = _SETTING_VALUES.get(type(setting))
    return _MISSING if make is None else make(rng, setting)


def _reading(rng: random.Random, slot: int) -> ComparedReading:
    return ComparedReading(
        rng.choice(("p1", "p2", "p9")),
        rng.choice(("t1", "t2", "t9")),
        rng.choice((None, "pA", "s2")),
        slot=slot,
        window=rng.choice((None, (2, 5))),
    )


def _selection(rng: random.Random, view: ViewRequest) -> dict[str, Any]:
    """The trial the Share panel names, and those it compares with it."""
    selection: dict[str, Any] = {
        "participant_id": view.participant,
        "trial_id": view.trial,
        "screen_id": view.screen,
        "full_fix_range": rng.choice((None, (1, 40), (2, 9))),
    }
    if view.compare is not None:
        b = view.compare.b
        selection["compare"] = {
            "participant_id": rng.choice((b.participant, "")),
            "trial_id": b.trial,
            "screen_id": b.screen,
            "source": rng.choice((None, DEMO_CHOICE, "Somewhere else", "Other upload")),
        }
        selection["compare_extras"] = list(view.compare.extras)
        selection["compare_full_fix_range"] = rng.choice((None, (1, 40), (1, 9)))
    return selection


def _datasets_and_drafts(rng: random.Random, state: dict[str, Any]) -> None:
    """Added datasets, a drawn scanpath and a Comparisons Match."""
    if rng.random() < 0.6:
        state["_datasets"] = {
            "My upload": rng.choice(
                (
                    {},
                    {"fixations": _FIXATIONS, "words": None},
                    {"authoring": True, "raw_gaze": _FIXATIONS},
                    {"authoring": True},
                )
            ),
            "Other upload": {},
        }
    if rng.random() < 0.3:
        state["export_figure_width"] = rng.choice((None, 12.0))
    if rng.random() < 0.5:
        text = rng.choice(("One two three.", "Read this line."))
        layout = rng.choice(
            (dict(DEFAULT_LAYOUT), {**DEFAULT_LAYOUT, "character_width": 16})
        )
        state["_manual_scanpath_drafts"] = {
            AUTHOR_CHOICE: (text, layout, default_events(layout_text(text, **layout)))
        }
    if rng.random() < 0.3:
        state[MATCH_SHARE_STATE_KEY] = rng.choice(("same_text", "participant_id"))
        state[MULTI_VIEW] = rng.choice((MULTI_VIEW_OVERLAY, "grid"))


def _session(rng: random.Random, view: ViewRequest) -> dict[str, Any]:
    """Session settings for a random subset of `SETTINGS`, and a selection."""
    state: dict[str, Any] = {}
    for key, setting in SETTINGS.items():
        if rng.random() < 0.3:
            value = _setting_value(rng, setting)
            if value is not _MISSING:
                state[key] = value
    state["_share_selection"] = _selection(rng, view)
    for key in (
        "single_animate",
        "single_fix_range_user_set",
        "single_compare_fix_range_user_set",
        "single_fix_range_all_trials",
        "_auto_replay_fixations",
        "share_prepare_figure",
        "global_show_title",
        "global_show_caption",
    ):
        if rng.random() < 0.4:
            state[key] = rng.random() < 0.5
    if rng.random() < 0.5:
        state["single_fix_range"] = (2, rng.choice((9, rng.randrange(3, 40))))
    if rng.random() < 0.3:
        state["single_compare_fix_range"] = (1, rng.choice((9, rng.randrange(2, 40))))
    _datasets_and_drafts(rng, state)
    return state


def _view(rng: random.Random) -> ViewRequest:
    kind = rng.choice(("static", "comparison", "animation"))
    compare = None
    if kind == "comparison" or (kind == "animation" and rng.random() < 0.5):
        extras = tuple(_reading(rng, slot) for slot in range(2, rng.randrange(2, 5)))
        compare = Comparison(
            b=_reading(rng, 1),
            extras=extras,
            layout=rng.choice(("overlay", "side_by_side", "stacked")),
            compare_stimulus=rng.choice(("both", "a", "b")),
            labels=rng.choice((None, ("A one", "B two"))),
            palette=rng.choice((None, "print", "high-contrast")),
        )
    return ViewRequest(
        mode=Mode.from_builder(kind, second_reading=compare is not None),
        settings=_figure_settings(rng, kind),
        participant=rng.choice(("p1", "p2", "p9")),
        trial=rng.choice(("t1", "t2", "t9")),
        screen=rng.choice((None, "pA", "s2")),
        canvas=rng.choice((None, (1920, 1080), (800, 600))),
        base_font_size=rng.choice((16, 12, 24)),
        font_family=rng.choice(("", "Courier New", "Arial")),
        title=rng.choice(("", "Hello {trial_id}")),
        caption=rng.choice(("", "Caption")),
        fix_index_range=rng.choice((None, (2, 9))),
        illustration_label=rng.choice(("auto", "show", "hide")),
        drift_correction=rng.choice((None, "Warp", "chain")),
        drift_connectors=rng.random() < 0.3,
        playback_speed=rng.choice((1.0, 0.5, 2.0)),
        autoplay=rng.random() < 0.7,
        compare=compare,
    )


def _plain(value: object) -> object:
    """``value`` as JSON the same way in every process."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in sorted(value.items(), key=str)}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(repr(_plain(v)) for v in value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, pd.DataFrame):
        return value.to_dict(orient="list")
    return repr(value)


class _Streamlit:
    """The Streamlit calls these functions make, recorded instead of drawn."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.said: list[str] = []
        self.monkeypatch = monkeypatch
        st = url_state.st
        for name in ("toast", "warning", "info", "error"):
            monkeypatch.setattr(st, name, self._say(name))

    def _say(self, name: str):
        def say(body: object = "", *_args: object, **_kwargs: object) -> None:
            self.said.append(f"{name}: {body}")

        return say

    def run(self, state: dict[str, Any], call, query: dict[str, str] | None = None):
        self.said = []
        self.monkeypatch.setattr(url_state.st, "session_state", state)
        self.monkeypatch.setattr(url_state.st, "query_params", query or {})
        result = call()
        return {"result": _plain(result), "state": _plain(state), "said": self.said}


def _spoil_in(rng: random.Random, value: object, depth: int) -> None:
    """Replace or drop some of the fields under ``value``, ``depth`` levels deep."""
    if isinstance(value, list):
        for item in value:
            _spoil_in(rng, item, depth)
    if not isinstance(value, dict) or depth == 0:
        return
    for key in list(value):
        roll = rng.random()
        if roll < 0.12:
            value[key] = rng.choice(_JUNK)
        elif roll < 0.2:
            del value[key]
        else:
            _spoil_in(rng, value[key], depth - 1)


def _spoil(rng: random.Random, config: dict[str, Any]) -> dict[str, Any]:
    """``config`` with some of its fields replaced by junk or dropped."""
    spoiled = json.loads(json.dumps(config))
    for section in spoiled.values():
        _spoil_in(rng, section, 3)
    if rng.random() < 0.5:
        # The released files' own spelling of the legend placement.
        spoiled["legends"] = {
            **_legend_layout(rng),
            rng.choice(LEGEND_KINDS): rng.choice(_JUNK),
        }
    return spoiled


def _compare_styles(rng: random.Random) -> list[dict[str, Any]]:
    return [
        {
            **_style(rng),
            "saccade_width": rng.choice((1.0, 2.5)),
            "marker_size_range": rng.choice(([6, 20], [3, "x"], [10, 30])),
            "hollow": rng.random() < 0.5,
            "label_pattern": rng.choice(("", "Reader {participant_id}")),
            "box_color": rng.choice(("", _hex(rng))),
            "heatmap_colorscale": rng.choice(("", "Viridis", "Nope")),
            "box_line_opacity": rng.choice((None, 0.3, "x")),
            "box_fill_opacity": rng.choice((None, 0.7)),
            "fixation_flags": _fixation_flags(rng),
            "saccade_classes": rng.choice(([], ["regression", "zz"], ["zz"], None)),
        }
        for _ in range(rng.randrange(5))
    ]


def _config(
    rng: random.Random, view: ViewRequest, state: dict[str, Any]
) -> dict[str, Any]:
    return build_plot_config(
        view,
        viz_settings=view.settings,
        gaze_points=0,
        data_source="demo",
        app_version="0.0.0",
        exported_at="2026-01-01T00:00:00",
        state=state,
        compare_styles=_compare_styles(rng) if view.compare else None,
        print_size=rng.choice(
            (
                None,
                {"width": None, "unit": "mm", "dpi": 300},
                {"width": 85.0, "unit": rng.choice(("mm", "in", "cm")), "dpi": 600},
            )
        ),
    )


_SOURCES = (
    cs.SnippetSource(kind=cs.SOURCE_DEMO, label="Bundled demo"),
    cs.SnippetSource(kind=cs.SOURCE_EXAMPLE, label="Example study"),
    cs.SnippetSource(kind=cs.SOURCE_SYNTHETIC),
    cs.SnippetSource(kind=cs.SOURCE_UNKNOWN, note=cs.UNKNOWN_SOURCE_NOTE),
    cs.SnippetSource(kind="potec", options={"root": "d/PoTeC"}),
    cs.SnippetSource(
        kind=cs.SOURCE_ONESTOP,
        options={"root": "d/OneStop", "regime": "repeated", "parts": ["QA"]},
    ),
    cs.SnippetSource(kind=cs.SOURCE_MULTIPLEYE, options={"root": "d/MPE"}),
    cs.SnippetSource(
        kind=cs.SOURCE_FILES,
        options={
            "words": ["w.csv"],
            "fixations": ["f1.csv", "f2.csv"],
            "raw_gaze": ["g.csv"],
            "settings_file": "s.json",
        },
    ),
)


def _snippets(rng: random.Random, view: ViewRequest) -> list[object]:
    out: list[object] = []
    for source in _SOURCES:
        explicit = rng.random() < 0.3
        save = rng.choice((None, {"width": 900, "scale": 2}))
        for writer, output in (
            (cs.python_snippet, rng.choice(("", "out.png", "out.html"))),
            (cs.cli_snippet, rng.choice(("scanpath.png", "out.svg"))),
        ):
            result = writer(
                source, view, explicit=explicit, output=output, save_kwargs=save
            )
            out.append(_plain(result))
    return out


_CHOICES = (DEMO_CHOICE, AUTHOR_CHOICE, "My upload", "Other upload", "Not loaded")


@pytest.mark.parametrize("block", range(4))
def test_share_link_settings_file_and_snippets_pin(monkeypatch, block):
    """Every seeded case runs without raising; with ``SCANPATH_SNAPSHOT``
    set, writes what each produced.
    Odd blocks run with the experimental features (drift correction) on."""
    if block % 2:
        monkeypatch.setenv("SCANPATH_EXPERIMENTAL", "1")
    else:
        monkeypatch.delenv("SCANPATH_EXPERIMENTAL", raising=False)
    streamlit = _Streamlit(monkeypatch)
    combos, _, _ = build_combo_options(_FIXATIONS)
    restored, shared, snippets = [], [], []
    per_block = CASES // 4
    for seed in range(block * per_block, (block + 1) * per_block):
        rng = random.Random(seed)
        view = _view(rng)
        sender = _session(rng, view)
        config = _config(rng, view, sender)
        fixations = _FIXATIONS if rng.random() < 0.8 else _FIXATIONS.drop(columns="x")
        # Onto an empty session, and onto the sender's own, where what a
        # reader clears shows as a key gone.
        for doc, onto in (
            (config, {}),
            (_spoil(rng, config), {}),
            (config, copy.deepcopy(sender)),
        ):
            restored.append(
                streamlit.run(
                    onto,
                    lambda doc=doc, fixations=fixations: url_state._restore_plot_config(
                        doc, combos, fixations
                    ),
                )
            )
        for kwargs in (
            {},
            {"include_participant": False},
            {"include_trial": False, "with_digest": False},
        ):
            choice = rng.choice(_CHOICES)
            built = streamlit.run(
                dict(sender),
                lambda choice=choice, kwargs=kwargs: url_state._build_share_query(
                    choice, **kwargs
                ),
            )
            query = built["result"][0] if isinstance(built["result"], list) else ""
            params = dict(parse_qsl(query))
            if params and rng.random() < 0.3:
                spoilt = rng.choice(sorted(params))
                params[spoilt] = str(rng.choice(_JUNK))
            built["preset"] = streamlit.run({}, url_state.apply_url_preset, params)
            shared.append(built)
        snippets.append(_snippets(rng, view))
        for choice in _CHOICES:
            snippets.append(
                streamlit.run(
                    dict(sender),
                    lambda choice=choice: url_state._snippet_source(choice),
                )["result"]
            )
    for name, cases in (
        ("restore", restored),
        ("share", shared),
        ("snippets", snippets),
    ):
        text = _SHARE_ID.sub("#", json.dumps(cases, indent=1))
        write_snapshot(f"share_link_pins_{name}_{block}", text + "\n")
