"""The hosted apps install from ``requirements.txt``.

Streamlit Community Cloud installs from the first dependency file it finds, in
the order ``uv.lock``, ``Pipfile``, ``environment.yml``, ``requirements.txt``,
``pyproject.toml``. Any of the first three at the repository root would replace
``requirements.txt`` on the next deploy without an error, and ``pyproject.toml``
alone is read as a Poetry project, which it is not.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
#: The dependency files Cloud reads before requirements.txt.
_OUTRANKING = ("uv.lock", "Pipfile", "environment.yml")


def test_no_dependency_file_outranks_requirements_txt():
    # What git tracks is what Cloud clones; untracked local files don't count.
    tracked = subprocess.run(
        ["git", "ls-files", "--", *_OUTRANKING],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert tracked == []
    # `uv run` writes a uv.lock locally; it must stay out of the repository.
    ignored = (_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "uv.lock" in ignored


def test_requirements_txt_installs_the_project_alone():
    lines = (_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    requirements = [
        line.strip() for line in lines if line.strip() and not line.startswith("#")
    ]
    assert requirements == ["-e ."]
