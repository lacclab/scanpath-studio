"""Links, settings files and caches that users already hold keep restoring.

Each release's share links, Share → File settings files and recovery cache are
captured under `tests/fixtures/golden/v<release>/` by
`scripts/capture_golden.py`. Every capture must keep restoring to the state it
restored to when it was captured, so a refactor of the link reader, the
settings-file reader or the cache cannot quietly change what an old link opens.

Only the captured keys are compared: adding a setting never fails here. A
failure means a value users hold now restores differently. Fix the reader
(an alias, a migration), or, for a deliberate break, delete the affected keys
from the capture and name the break in a `changed`/`removed` changelog fragment.

The settings file, the annotations file, the designs file and the analysis
recipe are captured once per format version as well, under
`tests/fixtures/golden/formats/<format>-v<version>/`, and must keep reading as
they did: through the app, the API and the CLI.

`figures.json` pins how the public API draws a few figures on the bundled demo,
and `outputs.json` what the CLI's `export` writes: the bundle's files, its
`index.csv` and `columns.json`, and its tables' columns. When a change is meant
to alter them, re-capture with `scripts/capture_golden.py --figures` or
`--outputs`.
"""

from __future__ import annotations

import json
import shutil

import pytest

from tests import wire_golden as g

pytestmark = pytest.mark.usefixtures("experimental_off")


def _version(path) -> tuple[int, ...]:
    return tuple(int(part) for part in path.name.removeprefix("v").split("."))


RELEASES = sorted((p for p in g.GOLDEN.glob("v*") if p.is_dir()), key=_version)
#: One folder per file format version, `<format>-v<version>`.
FORMAT_CAPTURES = sorted(p for p in g.FORMATS.glob("*-v*") if p.is_dir())


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _cases(filename, *, need=None, captures=RELEASES):
    return [
        pytest.param(release, name, case, id=f"{release.name}-{name}")
        for release in captures
        if (release / filename).exists()
        for name, case in _load(release / filename).items()
        if need is None or need in case
    ]


def _captures_of(name: str) -> list:
    return [p for p in FORMAT_CAPTURES if p.name.rsplit("-v", 1)[0] == name]


def _report(what, problems):
    return (
        f"{what} restores differently ({len(problems)} key(s)):\n  "
        + "\n  ".join(problems[:20])
        + "\nUsers hold this. Fix the reader, or for a deliberate break remove the"
        " keys from the capture and say what breaks in the changelog fragment."
    )


def test_there_is_a_capture():
    assert RELEASES, f"no golden captures under {g.GOLDEN}"
    assert FIGURES, "figures.json pins no figure"
    assert OUTPUTS, "outputs.json pins no output"


def test_each_format_s_current_version_is_captured():
    """A file format whose version changed is captured before it is released."""
    missing = [
        g.format_dir(name, version).name
        for name, version in g.format_versions().items()
        if not g.format_dir(name, version).is_dir()
    ]
    assert not missing, (
        f"No capture of {', '.join(missing)}: run "
        "`uv run --extra test python scripts/capture_golden.py --formats`."
    )


@pytest.mark.parametrize("release", RELEASES, ids=lambda r: r.name)
def test_each_release_capture_is_complete(release):
    """A capture file emptied or deleted would silently drop its cases."""
    for name in ("links.json", "settings_restored.json", "cache_restored.json"):
        assert _load(release / name), f"{release.name}/{name} is empty or missing"
    assert (release / "cache" / "manifest.json").is_file()


@pytest.mark.parametrize(("release", "name", "case"), _cases("links.json"))
def test_a_share_link_restores_as_captured(release, name, case):
    problems = g.differences(case["state"], g.read_link(case["query"]))
    assert not problems, _report(f"The {release.name} link '{name}'", problems)


@pytest.mark.timeout(300)
@pytest.mark.parametrize(
    ("release", "name", "case"), _cases("links.json", need="app_state")
)
def test_a_share_link_opens_the_captured_view(release, name, case):
    """The whole app, not just the settings: the dataset and reading too."""
    problems = g.differences(case["app_state"], g.open_link_in_app(case["query"]))
    assert not problems, _report(
        f"The {release.name} link '{name}' in the app", problems
    )


@pytest.mark.timeout(300)
@pytest.mark.parametrize(
    ("release", "name", "expected"),
    _cases("settings_restored.json", captures=RELEASES + _captures_of("settings")),
)
def test_a_settings_file_restores_as_captured(release, name, expected):
    config = _load(release / "settings" / f"{name}.json")
    problems = g.differences(expected, g.read_settings_file(config))
    assert not problems, _report(f"The {release.name} settings file '{name}'", problems)


@pytest.mark.parametrize(
    ("capture", "name", "expected"),
    _cases("settings_view.json", captures=_captures_of("settings")),
)
def test_a_settings_file_reads_through_the_api_as_captured(capture, name, expected):
    """`api.figure_from_settings` and `render --settings` read the file."""
    config = _load(capture / "settings" / f"{name}.json")
    problems = g.differences(expected, g.read_settings_view(config))
    assert not problems, _report(
        f"The {capture.name} settings file '{name}' in the API", problems
    )


@pytest.mark.parametrize("capture", _captures_of("annotations"), ids=lambda p: p.name)
def test_an_annotations_file_imports_as_captured(capture):
    text = (capture / "annotations.json").read_text(encoding="utf-8")
    assert g.read_annotations_file(text) == _load(
        capture / "annotations_restored.json"
    ), f"The {capture.name} annotations file imports different annotations"


@pytest.mark.parametrize("capture", _captures_of("designs"), ids=lambda p: p.name)
def test_a_designs_file_imports_as_captured(capture):
    text = (capture / "designs.json").read_text(encoding="utf-8")
    expected = _load(capture / "designs_restored.json")
    restored = g.read_designs_file(text)
    assert set(restored["designs"]) == set(expected["designs"]), (
        f"The {capture.name} designs file imports different designs"
    )
    problems = [
        f"{design}: {problem}"
        for design, values in expected["designs"].items()
        for problem in g.differences(values, restored["designs"][design])
    ]
    assert not problems, _report(f"The {capture.name} designs file", problems)
    assert restored["notes"] == expected["notes"]


@pytest.mark.timeout(300)
@pytest.mark.parametrize("capture", _captures_of("recipe"), ids=lambda p: p.name)
def test_an_analysis_recipe_replays_as_captured(capture):
    """`scanpath-studio recipe` writes the table the recipe was saved with."""
    replayed = g.replay_recipe(capture / "recipe.json")
    assert replayed == _load(capture / "recipe_replayed.json"), (
        f"The {capture.name} recipe replays to a different table"
    )


@pytest.mark.parametrize(
    "release", [r for r in RELEASES if (r / "cache").is_dir()], ids=lambda r: r.name
)
def test_a_recovery_cache_restores_as_captured(release, tmp_path):
    # A copy: restoring may take the lock or migrate files in place.
    root = tmp_path / "cache"
    shutil.copytree(release / "cache", root)
    expected = _load(release / "cache_restored.json")
    restored = g.read_cache(root)
    problems = g.differences(expected["state"], restored["state"])
    problems += g.differences(expected["datasets"], restored["datasets"])
    assert not problems, _report(f"The {release.name} recovery cache", problems)
    assert restored["annotations"] == expected["annotations"], (
        f"The {release.name} recovery cache restores different annotations"
    )
    # Captures older than the metadata tables in `cache_session` hold none.
    assert restored["metadata"] == expected.get("metadata", {}), (
        f"The {release.name} recovery cache restores different metadata tables"
    )
    assert restored["frames"] == expected["frames"], (
        f"The {release.name} recovery cache restores different data"
    )


FIGURES = _load(g.GOLDEN / "figures.json")


@pytest.mark.parametrize("name", sorted(FIGURES))
def test_the_api_draws_the_captured_figure(name):
    case = FIGURES[name]
    actual = g.figure_digest(g.build_figure(case["kind"], case["options"]))
    assert actual == case["digest"], (
        f"'{name}' is drawn differently from its capture. If the change is meant "
        "to alter the figure, re-capture with `scripts/capture_golden.py "
        "--figures`; otherwise it is a regression."
    )


OUTPUTS = _load(g.OUTPUTS)


@pytest.mark.timeout(300)
def test_the_cli_writes_the_captured_export_bundle():
    annotations = g.format_dir("annotations", g.format_versions()["annotations"])
    expected = OUTPUTS["export_bundle"]
    actual = g.export_bundle_outputs(annotations / "annotations.json")
    changed = sorted(key for key in expected if actual.get(key) != expected[key])
    assert not changed, (
        f"`scanpath-studio export` writes a different {', '.join(changed)} from its "
        "capture. Scripts read these files and columns: if the change is meant, "
        "re-capture with `scripts/capture_golden.py --outputs` and say what "
        "changed in the changelog fragment; otherwise it is a regression."
    )
