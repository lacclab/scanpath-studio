"""Every control that does something looks like it does something.

A Streamlit ``type="tertiary"`` button or popover has no border and no fill:
it reads as plain text. The app keeps three clickable looks instead. An action
is a bordered button, a menu is a bordered pill with ⌄, and a click on a table
row is cued by link-coloured text. Tertiary is left only where the context
already says "click me": a row inside an open menu, an icon on a table row, a
✕ that dismisses a notice, a sortable column header, a table cell button. This
test lists those by key, so a new text-only control has to be argued for here.
"""

from __future__ import annotations

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent / "scanpath_studio"

# The key of each tertiary control allowed to stay text-only, with what tells
# a reader it can be clicked. An f-string key is written with ``{}`` for each
# replacement field, so an entry names one control and not every key that
# happens to share its start.
ALLOWED_TERTIARY = {
    "more_{}_tool_{}": "a row in the Essentials ＋ More menu",
    "wizard_guide_replay": "a row in the wizard's Setup help menu",
    "sample_invitation_dismiss": "an icon-only ✕ on a notice",
    "sps_cancelled_notice_close": "an icon-only ✕ on a notice",
    "compare_extra_remove_{}": "an icon-only ✕ on a Compare row",
    "compare_remove_b": "an icon-only ✕ on a Compare row",
    "design_apply_{}": "a preset's name inside its bordered row; the active one is primary",
    "design_more_{}_{}": "a row in a preset's open ⋯ menu",
    "design_more_export_{}": "a row in a preset's open ⋯ menu",
    "design_rename_go_{}": "an icon on a preset's row",
    "design_rename_cancel_{}": "an icon on a preset's row",
    "rail_{}_fold": "the ⌃ that folds a rail section",
    "plot_menu_{}": "a Plot controls settings menu, a full-width row that tints on hover",
    "dataset_sort_{}": "a sortable column header",
    "dataset_open_{}": "the overlay that makes a library row clickable; its name is link-coloured",
    "dataset_row_edit_{}": "an icon on a library row",
    "dataset_row_remove_{}": "an icon on a library row",
    "data_inspect_{}": "a table row drawn in the link colour",
}

# Calls that draw a tertiary control without a key of their own.
ALLOWED_UNKEYED = {
    "ButtonColumn": "a button cell in a table",
    "link_button": "a link with ↗ in its label, which opens a new tab",
}


def _skeletons(value: ast.expr) -> list[str]:
    """Every key a ``key=`` expression can take, with ``{}`` per field."""
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return [value.value]
    if isinstance(value, ast.JoinedStr):
        return [
            "".join(
                part.value if isinstance(part, ast.Constant) else "{}"
                for part in value.values
            )
        ]
    if isinstance(value, ast.IfExp):
        return _skeletons(value.body) + _skeletons(value.orelse)
    return ["<computed>"]


def _keys(call: ast.Call) -> list[str]:
    for keyword in call.keywords:
        if keyword.arg == "key":
            return _skeletons(keyword.value)
    return ["<no key>"]


def _can_be_tertiary(call: ast.Call) -> bool:
    """``type="tertiary"``, or a ``type=`` expression with that among its values."""
    return any(
        keyword.arg == "type"
        and any(
            isinstance(node, ast.Constant) and node.value == "tertiary"
            for node in ast.walk(keyword.value)
        )
        for keyword in call.keywords
    )


def _tertiary_calls():
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _can_be_tertiary(node):
                yield path, node


def _call_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def test_every_text_only_control_is_one_the_list_allows():
    stray = [
        f"{path.name}:{call.lineno} key={key!r}"
        for path, call in _tertiary_calls()
        if _call_name(call) not in ALLOWED_UNKEYED
        for key in _keys(call)
        if key not in ALLOWED_TERTIARY
    ]
    assert not stray, (
        "These tertiary controls read as plain text. Make each a bordered "
        "button (the default type), or add its key to ALLOWED_TERTIARY with "
        f"what shows it can be clicked: {stray}"
    )


def test_the_list_names_no_control_that_is_gone():
    keys = {key for _path, call in _tertiary_calls() for key in _keys(call)}
    unused = sorted(set(ALLOWED_TERTIARY) - keys)
    assert not unused, (
        f"ALLOWED_TERTIARY entries with no tertiary control left: {unused}"
    )
