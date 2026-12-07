"""A variant an agent's debugging leaves beside the real file (`auth_v2.py`,
`plots_old.py`, `utils_backup.py`) never reaches the repository: the fix goes
into the file itself."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

_LEFTOVER = re.compile(
    r"_(old|new|v\d+|backup|bak|fixed|simple|enhanced|temp|tmp|wip|draft|orig|copy)"
    r"\.\w+$",
    re.IGNORECASE,
)


def test_no_tracked_file_is_a_leftover_variant():
    root = Path(__file__).resolve().parent.parent
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split()
    assert [name for name in tracked if _LEFTOVER.search(name)] == []
