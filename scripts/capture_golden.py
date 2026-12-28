"""Capture this release's share links, settings files and cache as golden
fixtures (`tests/fixtures/golden/v<release>/`), each file format's current
version (`tests/fixtures/golden/formats/<format>-v<version>/`), the figure
digests (`tests/fixtures/golden/figures.json`) and the CLI's output
(`tests/fixtures/golden/outputs.json`).

Run it once per release, on the released code, from the repository root:

    uv run --extra test python scripts/capture_golden.py

`tests/test_wire_golden.py` then checks that every release's captures keep
restoring to the same state. A release's folder is never rewritten to make that
test pass: it is what users of that release hold. Only a deliberate,
changelogged break deletes the keys it breaks from a capture (say so in the
`changed`/`removed` fragment).

The settings file, the annotations file, the designs file and the analysis
recipe are also captured once per format version, as that version writes them;
a folder already there is never rewritten either, once a release writes that
version; until then a later change to the unreleased version re-captures it.
A change that bumps a format's version captures the new one before it is
released:

    uv run --extra test python scripts/capture_golden.py --formats

The figure digests and the CLI's output (an export bundle's files, its
`index.csv` and `columns.json`, and its tables' columns) are what the code
writes now, not something users hold, so a change meant to alter them
re-captures them:

    uv run --extra test python scripts/capture_golden.py --figures
    uv run --extra test python scripts/capture_golden.py --outputs

A change to a default setting adds a version to
`scanpath_studio/figures/link_defaults.json`, which says what a Share link leaves out:

    uv run --extra test python scripts/capture_golden.py --link-defaults
"""

from __future__ import annotations

import os

# The default build of a local install (as the test suite runs it), with
# nothing read from or written to the user's own cache.
os.environ.pop("SCANPATH_EXPERIMENTAL", None)
os.environ["SCANPATH_STUDIO_PERSIST"] = "0"
os.environ["SCANPATH_LOCAL_FS"] = "1"

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scanpath_studio import __release__  # noqa: E402
from scanpath_studio.dataio import metadata as md  # noqa: E402
from tests import wire_golden as g  # noqa: E402


def _stable(first: dict, second: dict) -> dict:
    """The keys two captures agree on; anything volatile is left out."""
    return {k: v for k, v in first.items() if k in second and second[k] == v}


def _write(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {path}")


def capture_links(out: Path) -> dict[str, str]:
    queries = {"maximal": g.write_link(g.maximal_link_state())}
    for name, state in g.palette_link_states().items():
        queries[f"palette: {name}"] = g.write_link(state)
    links = {
        name: {"query": q, "state": _stable(g.read_link(q), g.read_link(q))}
        for name, q in queries.items()
    }
    # One link through the whole app: the dataset and reading it opens on.
    maximal = queries["maximal"]
    links["maximal"]["app_state"] = _stable(
        g.open_link_in_app(maximal), g.open_link_in_app(maximal)
    )
    _write(out / "links.json", links)
    return queries


def capture_settings(
    out: Path,
    queries: dict[str, str],
    names: tuple[str, ...] = ("maximal", "palette: Print / grayscale"),
) -> None:
    expected = {}
    for name in names:
        config = g.write_settings_file(queries[name])
        slug = name.replace(": ", "-").replace(" / ", "-").replace(" ", "-").lower()
        _write(out / "settings" / f"{slug}.json", config)
        expected[slug] = _stable(
            g.read_settings_file(config), g.read_settings_file(config)
        )
    _write(out / "settings_restored.json", expected)


def capture_cache(out: Path) -> None:
    from scanpath_studio.dataio.persistence import save_state

    target = out / "cache"
    assert save_state(g.cache_session(), target), "the cache saved nothing"
    (target / ".scanpath-recovery.lock").unlink(missing_ok=True)
    print(f"wrote {target}/")
    reads = []
    for _ in range(2):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "cache"
            shutil.copytree(target, copy)
            reads.append(g.read_cache(copy))
    assert reads[0]["annotations"], "the cache restored no annotations"
    lost = {str(grain) for grain in md.Grain} - set(reads[0]["metadata"])
    assert not lost, f"the cache restored no {', '.join(sorted(lost))} metadata table"
    for field in ("column_names", "setup", "schemas"):
        assert f"{g.CACHE_DATASET}/{field}" in reads[0]["datasets"], (
            f"the cache restored no {field}"
        )
    _write(
        out / "cache_restored.json",
        {**reads[0], "state": _stable(reads[0]["state"], reads[1]["state"])},
    )


def capture_figures() -> None:
    figures = {}
    for name, (kind, options) in g.FIGURE_CASES.items():
        fig = g.build_figure(kind, options)
        assert fig.data, f"{name} draws nothing"
        digest = g.figure_digest(fig)
        assert digest == g.figure_digest(g.build_figure(kind, options)), (
            f"{name} is not deterministic"
        )
        figures[name] = {"kind": kind, "options": options, "digest": digest}
    _write(g.GOLDEN / "figures.json", figures)


def _capture_settings_format(out: Path) -> None:
    queries = {
        "maximal": g.write_link(g.maximal_link_state()),
        "palette: Print / grayscale": g.write_link(
            g.palette_link_states()["Print / grayscale"]
        ),
        "compared": g.COMPARED_LINK,
    }
    capture_settings(out, queries, tuple(queries))
    views = {}
    for path in sorted((out / "settings").glob("*.json")):
        config = json.loads(path.read_text(encoding="utf-8"))
        views[path.stem] = _stable(
            g.read_settings_view(config), g.read_settings_view(config)
        )
    _write(out / "settings_view.json", views)


def _capture_annotations_format(out: Path) -> None:
    text = g.write_annotations_file()
    (out / "annotations.json").parent.mkdir(parents=True, exist_ok=True)
    (out / "annotations.json").write_text(text, encoding="utf-8")
    print(f"wrote {out / 'annotations.json'}")
    _write(out / "annotations_restored.json", g.read_annotations_file(text))


def _capture_designs_format(out: Path) -> None:
    text = g.write_designs_file()
    (out / "designs.json").parent.mkdir(parents=True, exist_ok=True)
    (out / "designs.json").write_text(text, encoding="utf-8")
    print(f"wrote {out / 'designs.json'}")
    _write(out / "designs_restored.json", g.read_designs_file(text))


def _capture_recipe_format(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "recipe.json").write_text(g.write_recipe(), encoding="utf-8")
    print(f"wrote {out / 'recipe.json'}")
    _write(out / "recipe_replayed.json", g.replay_recipe(out / "recipe.json"))


_FORMAT_CAPTURES = {
    "settings": _capture_settings_format,
    "annotations": _capture_annotations_format,
    "designs": _capture_designs_format,
    "recipe": _capture_recipe_format,
}


def capture_formats() -> None:
    """Capture each format at its current version, unless already captured."""
    for name, version in g.format_versions().items():
        out = g.format_dir(name, version)
        if out.exists():
            print(f"{out} exists; kept")
            continue
        partial = out.with_name(out.name + ".partial")
        shutil.rmtree(partial, ignore_errors=True)
        _FORMAT_CAPTURES[name](partial)
        partial.rename(out)
        print(f"captured {out}")


def capture_outputs() -> None:
    annotations = g.format_dir("annotations", g.format_versions()["annotations"])
    bundle = g.export_bundle_outputs(annotations / "annotations.json")
    assert bundle == g.export_bundle_outputs(annotations / "annotations.json"), (
        "the export bundle is not deterministic"
    )
    _write(g.OUTPUTS, {"export_bundle": bundle})


def capture_link_defaults() -> None:
    """Bring `link_defaults.json` up to today's defaults: a new version holding
    what changed. A stored version is never rewritten: the online app writes it
    into links as soon as it is on main."""
    from scanpath_studio.figures import link_defaults

    path = ROOT / "scanpath_studio" / "figures" / link_defaults.FILE_NAME
    entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    # Compared under the names links use now, so a rename is not a change.
    stored = link_defaults.versions() if entries else ()
    now, before = g.current_link_defaults(), link_defaults.merged(stored)
    changed = {
        part: {
            name: now[part].get(name)
            for name in {**before[part], **now[part]}
            if now[part].get(name) != before[part].get(name)
        }
        for part in ("settings", "implied", "palettes")
    }
    if now["summary_fields"] != before["summary_fields"]:
        changed["summary_fields"] = now["summary_fields"]
    if entry := {part: values for part, values in changed.items() if values}:
        entries.append(entry)
    _write(path, entries)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group()
    which.add_argument(
        "--figures", action="store_true", help="re-capture only the figure digests"
    )
    which.add_argument(
        "--formats",
        action="store_true",
        help="capture only the file format versions not captured yet",
    )
    which.add_argument(
        "--outputs", action="store_true", help="re-capture only the CLI's output"
    )
    which.add_argument(
        "--link-defaults",
        action="store_true",
        help="only update the defaults a Share link leaves out",
    )
    args = parser.parse_args()
    if args.link_defaults:
        capture_link_defaults()
        return
    if args.figures:
        capture_figures()
        return
    if args.formats:
        capture_formats()
        return
    if args.outputs:
        capture_outputs()
        return
    out = g.GOLDEN / f"v{__release__}"
    if out.exists():
        sys.exit(f"{out} exists; a release's captures are never rewritten")
    # Written aside and moved into place at the end, so a capture that fails
    # part-way leaves nothing that looks like a finished one.
    partial = out.with_name(out.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    queries = capture_links(partial)
    capture_settings(partial, queries)
    capture_cache(partial)
    partial.rename(out)
    print(f"captured {out}")
    capture_formats()
    capture_figures()
    capture_outputs()


if __name__ == "__main__":
    main()
