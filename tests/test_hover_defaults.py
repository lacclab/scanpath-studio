"""The default hover fields are declared once, in `figure_style`, and every
surface reads them there: the rail's seed, a settings file that names no list,
the comparison builder and the API's canonical defaults. A copy spelled out
elsewhere would let the app, a restored file and a script drift apart."""

from __future__ import annotations

import ast
from pathlib import Path

from scanpath_studio import api
from scanpath_studio.figures import figure_fields, plots
from scanpath_studio.figures.figure_style import (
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
    assert default_word_hover_fields("first_fixation_duration_ms") == [
        *WORD_HOVER_BASE_FIELDS,
        "first_fixation_duration_ms",
    ]


#: Named lists that share a default's leading fields on purpose: what the
#: fixation hover's lead line can write.
_ALLOWED = {"FIXATION_HEAD_FIELDS"}

_PREFIXES = (WORD_HOVER_BASE_FIELDS, DEFAULT_FIXATION_HOVER_FIELDS)

#: Lists that start like a default but are not hover fields: the words
#: columns the Data page shows.
_NOT_HOVER = {("text", "word_id", "line_idx", "x", "y", "width", "height")}


def _hover_list_copies(source: str) -> list[tuple[str, ...]]:
    """String lists and tuples that start like a default hover list — a copy,
    whole, shortened or extended — outside the allowed named constants."""
    tree = ast.parse(source)
    allowed = {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        and any(
            isinstance(target, ast.Name) and target.id in _ALLOWED
            for target in (
                node.targets if isinstance(node, ast.Assign) else [node.target]
            )
        )
    }
    copies = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.List, ast.Tuple)) or id(node) in allowed:
            continue
        items = tuple(getattr(item, "value", None) for item in node.elts)
        if not all(isinstance(item, str) for item in items) or items in _NOT_HOVER:
            continue
        if any(items[: len(prefix)] == prefix for prefix in _PREFIXES):
            copies.append(items)
    return copies


def test_no_other_module_spells_out_a_default_hover_list():
    copies = {
        path.name: found
        for path in PACKAGE.rglob("*.py")
        if path.name != "figure_style.py"
        and (found := _hover_list_copies(path.read_text("utf-8")))
    }
    assert not copies, f"read the defaults from figure_style instead: {copies}"


def test_the_guard_catches_a_lengthened_or_shortened_copy():
    assert _hover_list_copies(
        'x = ["text", "word_id", "line_idx", "first_fixation_duration_ms"]'
    )
    assert _hover_list_copies('x = ("order_in_trial", "duration_ms", "word_id", "eye")')
    assert not _hover_list_copies(
        'FIXATION_HEAD_FIELDS = ("order_in_trial", "duration_ms", "word_id")'
    )


def test_the_lead_line_can_write_every_default_fixation_field():
    assert set(DEFAULT_FIXATION_HOVER_FIELDS) <= set(plots.FIXATION_HEAD_FIELDS)
