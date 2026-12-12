"""Write what a release build was made from, beside the files it made.

``python scripts/build_manifest.py dist/*.whl dist/*.tar.gz --out dist`` writes
two files into ``--out``:

- ``<name>.json`` — the build manifest: the revision, each file's SHA-256 and
  size, the OS, architecture and Python, every installed distribution with its
  version, and the build backend each wheel names in its ``WHEEL`` file (the
  isolated environment ``python -m build`` makes is gone by then; the wheel
  still records which backend wrote it).
- ``<sums>`` — the files' SHA-256 sums, one ``<hex>  <name>`` line each, the
  format ``sha256sum -c`` reads.

The release workflows attach both to the GitHub release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import zipfile
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any


def sha256(path: Path) -> str:
    """The file's SHA-256, read in chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def revision() -> str:
    """The commit built: ``GITHUB_SHA`` on CI, else the checkout's HEAD."""
    if sha := os.environ.get("GITHUB_SHA"):
        return sha
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return out.stdout.strip()


def wheel_generator(path: Path) -> str | None:
    """The ``Generator:`` line of a wheel's ``WHEEL`` file: its build backend."""
    if path.suffix != ".whl":
        return None
    try:
        with zipfile.ZipFile(path) as wheel:
            name = next(n for n in wheel.namelist() if n.endswith(".dist-info/WHEEL"))
            text = wheel.read(name).decode("utf-8")
    except (OSError, StopIteration, zipfile.BadZipFile, UnicodeDecodeError):
        return None
    for line in text.splitlines():
        key, _, value = line.partition(":")
        if key.strip() == "Generator":
            return value.strip()
    return None


def installed() -> dict[str, str]:
    """Every distribution in this environment, by normalised name."""
    found: dict[str, str] = {}
    for dist in metadata.distributions():
        name = dist.metadata.get("Name")
        if name:
            found[name.lower().replace("_", "-")] = dist.version
    return dict(sorted(found.items()))


def manifest(files: list[Path]) -> dict[str, Any]:
    """The manifest for ``files``, as a JSON-ready mapping."""
    return {
        "revision": revision(),
        "ref": os.environ.get("GITHUB_REF", ""),
        "run": (
            f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}"
            f"/actions/runs/{os.environ['GITHUB_RUN_ID']}"
            if {"GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"}
            <= os.environ.keys()
            else ""
        ),
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "os": platform.platform(terse=True),
        "machine": platform.machine(),
        "python": sys.version.split()[0],
        "files": [
            {
                "name": path.name,
                "sha256": sha256(path),
                "size": path.stat().st_size,
                **({"backend": gen} if (gen := wheel_generator(path)) else {}),
            }
            for path in files
        ],
        "distributions": installed(),
    }


def main(argv: list[str] | None = None) -> int:
    """Write the manifest and the sums file; 1 when a named file is missing."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="folder to write to")
    parser.add_argument("--name", default="build-manifest", help="manifest stem")
    parser.add_argument("--sums", default="SHA256SUMS", help="sums file name")
    args = parser.parse_args(argv)
    missing = [str(p) for p in args.files if not p.is_file()]
    if missing:
        print(f"not a file: {', '.join(missing)}", file=sys.stderr)
        return 1
    data = manifest(sorted(args.files, key=lambda p: p.name))
    args.out.mkdir(parents=True, exist_ok=True)
    # Bytes, not text: on Windows text mode writes CRLF, and a name read back
    # from a sums line would end in a carriage return.
    (args.out / f"{args.name}.json").write_bytes(
        (json.dumps(data, indent=2) + "\n").encode("utf-8")
    )
    (args.out / args.sums).write_bytes(
        "".join(f"{f['sha256']}  {f['name']}\n" for f in data["files"]).encode()
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
