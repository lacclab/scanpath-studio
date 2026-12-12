"""A variant an agent's debugging leaves beside the real file (`auth_v2.py`,
`plots_old.py`, `utils_backup.py`) never reaches the repository: the fix goes
into the file itself."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

_LEFTOVER = re.compile(
    # A marked copy: `plots_old.py`, `plots_v2_final.py`, `plots copy 2.py`
    # (macOS's duplicate) … A hyphen is not a marker: `whats-new.md` is a page.
    r"[_ ](old|new|v\d+|backup|bak|fixed|simple|enhanced|temp|tmp|wip|draft|orig"
    r"|copy)([_ ](final|\d+))?\.\w+$"
    # … or a backup suffix after the real name: `plots.py.orig` (a merge
    # tool's), `plots.py.bak`, `plots.py.rej`.
    r"|\.(orig|bak|rej)$",
    re.IGNORECASE,
)


def test_no_tracked_file_is_a_leftover_variant():
    root = Path(__file__).resolve().parent.parent
    tracked = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split("\0")
    assert [name for name in tracked if _LEFTOVER.search(name)] == []


@pytest.mark.parametrize(
    "name",
    [
        "plots_old.py",
        "plots copy 2.py",
        "plots_v2_final.py",
        "plots copy.py",
        "plots.py.orig",
        "plots.py.bak",
        "auth_v2.py",
    ],
)
def test_the_pattern_catches_each_leftover_form(name):
    assert _LEFTOVER.search(name)
