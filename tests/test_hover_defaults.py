"""The default hover fields are declared once, in `figure_style`, and every
surface reads them there: the rail's seed, a settings file that names no list,
the comparison builder and the API's canonical defaults. A copy spelled out
elsewhere would let the app, a restored file and a script drift apart."""

from __future__ import annotations

import ast
from pathlib import Path

from scanpath_studio import api, figure_fields
from scanpath_studio.figure_style import (
    DEFAULT_FIXATION_HOVER_FIELDS,
    DEFAULT_WORD_HOVER_MEASURE,
    WORD_HOVER_BASE_FIELDS,
    default_word_hover_fields,
)

PACKAGE = Path(api.__file__).resolve().parent


def test_the_api_opens_on_the_declared_hover_fields():
    defaults = api.CANONICAL_FIGURE_DEFAULTS
    assert defaults["fixation_hover_fields"] == list(DEFAULT_FIXATION_HOVER_FIELDS)
    assert defaults["word_hover_fields"] == default_word_hover_fields()
    assert figure_fields.default("word_hover_measure") == DEFAULT_WORD_HOVER_MEASURE


def test_the_word_hover_adds_its_measure_only_when_there_is_one():
    assert default_word_hover_fields(None) == list(WORD_HOVER_BASE_FIELDS)
    assert default_word_hover_fields("") == list(WORD_HOVER_BASE_FIELDS)
    assert default_word_hover_fields("first_fixation_ms") == [
        *WORD_HOVER_BASE_FIELDS,
        "first_fixation_ms",
    ]


def _literal_sequences(source: str) -> set[tuple[str, ...]]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            items = [getattr(item, "value", None) for item in node.elts]
            if all(isinstance(item, str) for item in items):
                found.add(tuple(items))
    return found


def test_no_other_module_spells_out_a_default_hover_list():
    declared = {DEFAULT_FIXATION_HOVER_FIELDS, WORD_HOVER_BASE_FIELDS}
    copies = {
        path.name
        for path in PACKAGE.glob("*.py")
        if path.name != "figure_style.py"
        and declared & _literal_sequences(path.read_text("utf-8"))
    }
    assert not copies, f"read the defaults from figure_style instead: {copies}"
