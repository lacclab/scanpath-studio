"""Build the sample data archive the package downloads, and print its pin.

``uv run python scripts/build_sample_data_archive.py`` writes
``dist/scanpath-studio-sample-data-v<N>.zip`` from the repository's
``scanpath_studio/sample_data/`` and prints its SHA-256 and size beside the
values `scanpath_studio.dataio.sample_store` pins. The archive is the same, byte for
byte, on every machine (`sample_store.write_archive`), so a rebuild from the
same files always matches the published asset.

The archive is published once per version of the sample data, as the only
asset of a GitHub pre-release of its own (``sample_store.ARCHIVE_TAG``), never
as part of an app release; CONTRIBUTING.md → *The sample data archive* has
the steps. ``--check`` exits non-zero when the built archive is not the
pinned one: the files changed, so they need a new tag and pin.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scanpath_studio.dataio import sample_store  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "dist",
        help="The folder to write the archive into (default: dist/).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit 1 unless the archive is the one sample_store pins.",
    )
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    archive = args.out / sample_store.ARCHIVE_NAME
    digest = sample_store.write_archive(
        ROOT / "scanpath_studio" / "sample_data", archive
    )
    size = archive.stat().st_size
    pinned = (sample_store.ARCHIVE_SHA256, sample_store.ARCHIVE_SIZE) == (digest, size)
    print(archive)
    print(f"sha256  {digest}")
    print(f"size    {size} bytes")
    print(f"url     {sample_store.ARCHIVE_URL}")
    if pinned:
        print("This is the archive sample_store pins.")
        return 0
    print(
        "This is NOT the archive sample_store pins "
        f"(sha256 {sample_store.ARCHIVE_SHA256}, {sample_store.ARCHIVE_SIZE} bytes): "
        "publish it under a new ARCHIVE_TAG and pin its sha256 and size."
    )
    return 1 if args.check else 0


if __name__ == "__main__":
    raise SystemExit(main())
