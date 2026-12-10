"""`scripts/build_manifest.py` records what a release build was made from.

The release workflows run it beside the wheel, the sdist and each desktop
archive; these tests pin what it writes on files made here.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "build_manifest.py"
_SPEC = importlib.util.spec_from_file_location("build_manifest", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
build_manifest = importlib.util.module_from_spec(_SPEC)
sys.modules["build_manifest"] = build_manifest
_SPEC.loader.exec_module(build_manifest)


def _wheel(path: Path, generator: str | None) -> Path:
    with zipfile.ZipFile(path, "w") as wheel:
        lines = ["Wheel-Version: 1.0"]
        if generator:
            lines.append(f"Generator: {generator}")
        wheel.writestr("pkg-1.0.dist-info/WHEEL", "\n".join(lines) + "\n")
        wheel.writestr("pkg/__init__.py", "")
    return path


@pytest.fixture
def built(tmp_path: Path) -> list[Path]:
    dist = tmp_path / "dist"
    dist.mkdir()
    wheel = _wheel(dist / "pkg-1.0-py3-none-any.whl", "setuptools (80.9.0)")
    sdist = dist / "pkg-1.0.tar.gz"
    sdist.write_bytes(b"not really a tarball")
    return [wheel, sdist]


def test_the_manifest_and_sums_name_every_file(built, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_SHA", "a" * 40)
    out = tmp_path / "release"
    assert build_manifest.main([*map(str, built), "--out", str(out)]) == 0
    data = json.loads((out / "build-manifest.json").read_text())
    assert data["revision"] == "a" * 40
    assert data["python"] == sys.version.split()[0]
    assert "pytest" in data["distributions"]
    files = {f["name"]: f for f in data["files"]}
    for path in built:
        entry = files[path.name]
        assert entry["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert entry["size"] == path.stat().st_size
    assert files["pkg-1.0-py3-none-any.whl"]["backend"] == "setuptools (80.9.0)"
    assert "backend" not in files["pkg-1.0.tar.gz"]
    # The format `sha256sum -c` reads, from the files' own folder.
    raw = (out / "SHA256SUMS").read_bytes()
    assert b"\r" not in raw  # written as bytes, never text-mode CRLF
    sums = raw.decode().splitlines()
    by_name = sorted(built, key=lambda p: p.name)
    assert sums == [f"{files[p.name]['sha256']}  {p.name}" for p in by_name]


def test_the_sums_file_checks_with_sha256sum(built, tmp_path):
    out = tmp_path / "release"
    build_manifest.main([*map(str, built), "--out", str(out), "--sums", "SUMS"])
    tool = ["sha256sum", "-c"] if _has("sha256sum") else ["shasum", "-a", "256", "-c"]
    if not _has(tool[0]):
        pytest.skip("no sha256sum or shasum here")
    checked = subprocess.run(
        [*tool, str(out / "SUMS")], cwd=built[0].parent, capture_output=True
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_a_wheel_without_a_generator_has_no_backend(tmp_path):
    wheel = _wheel(tmp_path / "pkg-1.0-py3-none-any.whl", None)
    assert build_manifest.wheel_generator(wheel) is None
    assert build_manifest.wheel_generator(tmp_path / "missing.whl") is None


def test_a_missing_file_fails_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "release"
    assert build_manifest.main([str(tmp_path / "nope.whl"), "--out", str(out)]) == 1
    assert "nope.whl" in capsys.readouterr().err
    assert not out.exists()


def _has(command: str) -> bool:
    import shutil

    return shutil.which(command) is not None
