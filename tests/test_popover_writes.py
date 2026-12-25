"""A late input from a closed popover cannot overwrite a programmatic change.

Which keys live in a popover is read from the running app, in every view,
subtab and mode that draws a popover. Every plain assignment to session state
whose key the source names — a literal, a module constant, or an f-string
pattern — is checked against them. A write through a helper's argument
(`url_state._RestoreContext.put`), a loop over keys, or a key computed at run
time names none here, and stays a reviewer's check (REVIEW.md).
"""

from __future__ import annotations

import ast
import importlib
import pkgutil
import re
from collections.abc import Mapping
from functools import cache
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import scanpath_studio
from scanpath_studio.constants import (
    DATA_INSPECTION_KEY,
    VIEW_CORPUS,
    VIEW_DATA,
    VIEW_SCANPATH,
)
from scanpath_studio.session_keys import CORPUS_SUBTAB
from scanpath_studio.widget_model import editor_bindings
from tests.conftest import APP_SCRIPT, pin_view

_ANIMATE = {"single_animate": True}
_COMPARE = {"single_compare_toggle": True}


def _states() -> list[tuple[str, Mapping[str, object], str]]:
    """``(view, state, ui)`` for every view, subtab and mode that draws a
    popover: the plot alone, replayed and compared, in both modes; each
    Scanpath subtab; each Corpus Analysis subtab; each Data page panel."""
    from scanpath_studio.tabs import subtab_labels_for

    states: list[tuple[str, Mapping[str, object], str]] = [
        (VIEW_SCANPATH, state, ui)
        for ui in ("full", "essentials")
        for state in ({}, _ANIMATE, _COMPARE)
    ]
    states += [
        (VIEW_SCANPATH, _COMPARE | _ANIMATE, "full"),
        (VIEW_SCANPATH, _COMPARE | {"global_show_raw_gaze": True}, "full"),
    ]
    states += [
        (VIEW_SCANPATH, {"single_subtab": label}, "full")
        for label in subtab_labels_for(simple=False, line_assignment=True)
    ]
    states += [
        (VIEW_CORPUS, {CORPUS_SUBTAB: name}, "full")
        for name in (
            "Overview",
            "Text characteristics",
            "Per text",
            "Per participant",
            "Groups",
            "Per sentence",
        )
    ]
    states += [
        (VIEW_DATA, {DATA_INSPECTION_KEY: name}, "full")
        for name in ("Overview", "Tables", "Data checks", "Annotations")
    ]
    return states


#: Plain writes to a popover key: ``module.function`` → the keys it writes,
#: and why the browser's echo cannot undo them.
ALLOWED = {
    "plot_navigation.open_destination": (
        {"plot_filter_readings"},
        "the callback opens the menu and section holding the "
        "widget in the same write, so the widget mounts with the written value",
    ),
    "tabs._apply_anim_quality": (
        {"plot_detail_frame_timing"},
        "opens the frame-timing section beside the quality control; whether the "
        "user or an echo fires the callback, an open section is harmless",
    ),
    "analysis_pool._clear_pool_filters": (
        {"corpus_pool_popover"},
        "the popover's own open state, closed by the Clear button inside it, "
        "which is open as the click lands",
    ),
}

#: Plain writes the echo can undo, or whose widget's ``on_change`` can act on
#: the echo before the write: known bugs, each with how it shows. A hazard
#: found in review is listed here until it is fixed, so this check still stops
#: new ones; fixing one leaves its entry stale, which fails below until the
#: entry is dropped.
ECHO_HAZARDS: dict[str, tuple[set[str], str]] = {}


def _listed(where: str) -> set[str]:
    return ALLOWED.get(where, (set(), ""))[0] | ECHO_HAZARDS.get(where, (set(), ""))[0]


def _keys_in(node) -> set[str]:
    found: set[str] = set()
    key = getattr(node, "key", None)
    if isinstance(key, str):
        found.add(key)
    children = getattr(node, "children", None)
    if isinstance(children, dict):
        for child in children.values():
            found |= _keys_in(child)
    return found


@cache
def _popover_keys() -> tuple[frozenset[str], frozenset[str]]:
    keys: set[str] = set()
    models: set[str] = set()
    for view, state, ui in _states():
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        at.query_params["ui"] = ui
        for key, value in state.items():
            at.session_state[key] = value
        for menu in ("fix", "sac", "stim", "heatmap", "rawgaze", "boxes"):
            at.session_state[f"plot_menu_{menu}"] = True
        pin_view(at, view)
        # One run draws the requested view with every popover it has; a
        # rerun of the same state draws the same keys.
        at.run()
        assert not at.exception, at.exception
        bindings = editor_bindings(at.session_state)
        for popover in at.get("popover"):
            controls = _keys_in(popover)
            keys.update(controls)
            models.update(bindings[key] for key in controls if key in bindings)
    return frozenset(keys), frozenset(models)


def _session_names(function: ast.AST) -> set[str]:
    """Names that hold session state in ``function``: ``ss`` by convention, and
    any name it binds to ``st.session_state``."""
    names: set[str] = {"ss"}
    for node in ast.walk(function):
        if isinstance(node, ast.Assign) and (
            ast.unparse(node.value) == "st.session_state"
        ):
            names |= {t.id for t in node.targets if isinstance(t, ast.Name)}
    return names


def _keys_named(key: ast.AST, module_name: str, popover: frozenset[str]) -> set[str]:
    if isinstance(key, ast.Constant) and isinstance(key.value, str):
        return {key.value} & popover
    if isinstance(key, ast.JoinedStr):
        # Each `{…}` as one underscore-free word, as `{prefix}` or `{idx}` is.
        pattern = "".join(
            re.escape(str(part.value))
            if isinstance(part, ast.Constant)
            else "[A-Za-z0-9]*"
            for part in key.values
        )
        return {k for k in popover if re.fullmatch(pattern, k)}
    if isinstance(key, (ast.Name, ast.Attribute)):
        value = importlib.import_module(f"scanpath_studio.{module_name}")
        for part in ast.unparse(key).split("."):
            value = getattr(value, part, None)
        return {value} & popover if isinstance(value, str) else set()
    return set()


def _direct_writes(popover: frozenset[str]) -> dict[str, set[str]]:
    """``module.function`` → the popover keys it writes to session state with
    a plain assignment."""
    package = Path(scanpath_studio.__file__).parent
    writes: dict[str, set[str]] = {}
    for info in pkgutil.iter_modules([str(package)]):
        tree = ast.parse((package / f"{info.name}.py").read_text(encoding="utf-8"))
        functions = [
            node
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        for function in functions:
            session = _session_names(function)
            # Only the function's own statements: a nested function is its own.
            nested = {
                id(inner)
                for child in function.body
                for inner in ast.walk(child)
                if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef))
                for inner in ast.walk(inner)
            }
            for node in ast.walk(function):
                if id(node) in nested:
                    continue
                targets = (
                    node.targets
                    if isinstance(node, ast.Assign)
                    else [node.target]
                    if isinstance(node, ast.AugAssign)
                    else []
                )
                for target in targets:
                    if not isinstance(target, ast.Subscript):
                        continue
                    holder = ast.unparse(target.value)
                    if holder != "st.session_state" and holder not in session:
                        continue
                    keys = _keys_named(target.slice, info.name, popover)
                    if keys:
                        where = f"{info.name}.{function.name}"
                        writes.setdefault(where, set()).update(keys)
    return writes


@pytest.mark.timeout(600)
def test_a_write_to_a_popover_widget_holds_against_its_echo():
    """Every plain write to a popover widget's key is listed: with why the
    browser's echo cannot undo it, or as a known hazard. Other settings use a separate editor key."""
    popover, models = _popover_keys()
    # Check the settings reached by the walk, independently of which
    # temporary control identities were used to display them.
    assert {"global_show_saccade_arrows", "anim_quality"} <= models
    assert any(key.startswith("cmp0_") for key in models)

    # A preset or a settings file writes the figure model directly. No
    # popover may send a native widget value on one of those same keys.
    from scanpath_studio.presets import is_design_key

    assert not {key for key in popover if is_design_key(key)}
    writes = _direct_writes(popover)
    unlisted = {
        where: sorted(keys - _listed(where))
        for where, keys in writes.items()
        if keys - _listed(where)
    }
    assert not unlisted, (
        "these write a popover widget's key directly. Once its popover has "
        "been open, the browser sends the old value back on the next rerun, so "
        "the write snaps back: use a model editor, or list the key in "
        f"ALLOWED with why it holds: {unlisted}"
    )
    stale = sorted(
        f"{where} {sorted(keys - writes.get(where, set()))}"
        for listing in (ALLOWED, ECHO_HAZARDS)
        for where, (keys, _why) in listing.items()
        if keys - writes.get(where, set())
    )
    assert not stale, f"no longer written directly; drop the entry: {stale}"
