"""The docs' generated content.

``scripts/docs_support.py`` writes the parts of the site that are read from
the code rather than restated: the CLI and figure-option references, the Cite
and Changelog pages, the gallery's figures. The docs build runs it too
(``mkdocs build --strict`` fails on an exception), but these catch a break in
the ordinary test run, before anyone builds the site.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import docs_support  # noqa: E402

from scanpath_studio import api, cli  # noqa: E402
from scanpath_studio.ui import tour  # noqa: E402


def test_whats_new_uses_fragments_only_in_dev(monkeypatch):
    from changelog_fragments import Fragment

    from scanpath_studio import __release__

    monkeypatch.setattr(
        "changelog_fragments.load",
        lambda: ([Fragment((), "added", "Unreleased feature.")], []),
    )
    monkeypatch.setenv("SCANPATH_DOCS_CHANNEL", "stable")
    stable = docs_support.whats_new()
    assert f"v{__release__}" in stable
    assert "Unreleased feature." not in stable
    monkeypatch.setenv("SCANPATH_DOCS_CHANNEL", "dev")
    dev = docs_support.whats_new()
    assert "## In development" in dev
    assert "Unreleased feature." in dev
    assert stable in dev


@pytest.mark.parametrize(
    ("command", "parser"),
    [
        ("render", cli._render_parser),
        ("analyze", cli._analyze_parser),
        ("corpus", cli._corpus_parser),
        ("check", cli._check_parser),
        ("cache", cli._cache_parser),
        ("version", cli._version_parser),
        (
            "annotations export",
            lambda: cli._annotations_action_parser("export"),
        ),
        (
            "annotations import",
            lambda: cli._annotations_action_parser("import"),
        ),
    ],
)
def test_the_cli_reference_lists_every_flag(command, parser):
    page = docs_support.cli_reference(command)
    for action in parser()._actions:
        if action.help == argparse.SUPPRESS or isinstance(action, argparse._HelpAction):
            continue
        for flag in action.option_strings:
            assert f"`{flag}`" in page, f"{command}: {flag} missing"


def test_the_cli_reference_leaves_out_tracker_ids():
    page = docs_support.cli_reference("render")
    assert not re.search(r"\b(VIZ|PRE|EXP|CMP|DATA)-\d+\b", page)


def test_the_figure_option_reference_covers_every_option_once():
    page = docs_support.figure_options_reference()
    names = (
        set(api.figure_options())
        | set(api.figure_options("animation"))
        | set(api.figure_options("comparison"))
    )
    for name in names:
        assert page.count(f"| `{name}`") == 1, name


def test_the_figure_option_reference_describes_every_option():
    # Every row has a description: its flag's help, or a note for the few
    # options no flag sets.
    page = docs_support.figure_options_reference()
    rows = [line for line in page.splitlines() if line.startswith("| `")]
    assert rows
    for row in rows:
        assert row.rstrip("| ").split(" | ")[-1].strip(), row


def test_figure_reference_names_the_views_that_draw_the_option():
    rows = {
        line.split("`")[1]: line
        for line in docs_support.figure_options_reference().splitlines()
        if line.startswith("| `")
    }
    assert "*Single plot, Single replay.*" in rows["fixation_index_font_color"]
    assert (
        "`fixation_color` in `style_a` or `style_b`"
        in rows["fixation_index_font_color"]
    )
    assert "<br>*" not in rows["fixation_index_font_size"]
    assert "<br>*" not in rows["fixation_index_position"]
    assert "unless its style supplies one" in rows["marker_size_range"]
    assert "*Single plot.*" in rows["heatmap_style"]
    assert "*Single plot, Compare.*" in rows["heatmap_colorbar_length"]
    assert "<br>*" not in rows["raw_gaze_marker_size"]
    assert "*Single replay, Compare + Replay.*" in rows["gaze_history"]
    for name in (
        "compare_stimulus",
        "label_b",
        "fixation_flags_b",
        "style_a",
        "words_b",
    ):
        assert "*Compare, Compare + Replay.*" in rows[name]


def test_the_views_table_lists_each_option_that_skips_a_view_once():
    # The rows that name their views are exactly the options the table lists.
    partial = [
        line.split("`")[1]
        for line in docs_support.figure_options_reference().splitlines()
        if line.startswith("| `") and "<br>*" in line
    ]
    rows = {
        views.removeprefix("| "): re.findall(r"`(\w+)`", options)
        for views, options in (
            line.split(" | ", 1)
            for line in docs_support.option_views_reference().splitlines()
            if line.startswith("| ") and not line.startswith(("| Views", "| ---"))
        )
    }
    assert sorted(name for names in rows.values() for name in names) == sorted(partial)
    assert "heatmap_style" in rows["Single plot"]
    assert "fixation_index_font_color" in rows["Single plot, Single replay"]
    assert "grow_start" in rows["Single replay, Compare + Replay"]


def test_a_figure_option_without_a_section_fails_the_build():
    names = set().union(*docs_support._figure_kinds().values())
    with pytest.raises(RuntimeError, match="unplaced"):
        docs_support._option_topics(names | {"new_option"})


def test_the_published_references_leave_out_drift_correction(monkeypatch):
    # The site is built without SCANPATH_EXPERIMENTAL, so the experimental
    # feature's options and flags stay off it.
    monkeypatch.delenv("SCANPATH_EXPERIMENTAL", raising=False)
    assert "## Drift correction" not in docs_support.figure_options_reference()
    render = docs_support.cli_reference("render", heading="###")
    assert "--drift-correction" not in render
    assert "### Drift correction" not in render


def test_the_render_reference_is_split_by_topic():
    page = docs_support.cli_reference("render", heading="###")
    headings = re.findall(r"^### (.+)$", page, flags=re.MULTILINE)
    assert headings[:2] == ["Trial and output", "Input"]
    assert {"Fixations", "Heatmap", "Compare", "Size and export"} <= set(headings)
    assert len(headings) == len(set(headings))


def test_the_api_index_lists_what_the_page_documents():
    from scanpath_studio.dataio.corpora import CORPORA

    page = (ROOT / "docs" / "api.md").read_text(encoding="utf-8")
    expanded = docs_support.expand_corpus_loaders(page)
    documented = re.findall(r"^::: (\S+)$", expanded, flags=re.MULTILINE)
    index = docs_support.api_index()
    for corpus in CORPORA:
        path = f"scanpath_studio.dataio.{corpus.key}.load_{corpus.key}"
        assert documented.count(path) == 1
    for path in documented:
        assert f"][{path}] |" in index, path


def _heading_anchors(page: Path) -> set[str]:
    """The anchors a page's headings get: an explicit ``{ #id }``, else the
    toc extension's default slug (lower-case, punctuation dropped, spaces to
    hyphens)."""
    anchors = set()
    for line in page.read_text(encoding="utf-8").splitlines():
        match = re.match(r"#+\s+(.*?)\s*(?:\{\s*#([\w-]+)\s*\})?\s*$", line)
        if not match:
            continue
        title, explicit = match.groups()
        anchors.add(
            explicit
            or re.sub(r"[\s]+", "-", re.sub(r"[^\w\s-]", "", title).strip().lower())
        )
    return anchors


@pytest.mark.parametrize("tutorial", tour.TUTORIALS, ids=lambda t: t.id)
def test_every_in_app_tutorial_links_a_page_and_heading_that_exist(tutorial):
    # The "Matching written tutorial" button opens the docs page that
    # covers the task, so a renamed page or heading must fail here, not 404.
    url, _, fragment = tutorial.docs_url.partition("#")
    base = tour.DOCS_URL
    assert url.startswith(base), tutorial.docs_url
    path = url.removeprefix(base).strip("/")
    page = ROOT / "docs" / f"{path}.md"
    if not page.exists():
        page = ROOT / "docs" / path / "index.md"
    assert page.exists(), tutorial.docs_url
    if fragment:
        assert fragment in _heading_anchors(page), tutorial.docs_url


def test_the_citation_is_the_cff():
    text = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
    doi = re.search(r"^doi:\s*\"?([^\s\"]+)", text, re.MULTILINE).group(1)
    version = re.search(r"^version:\s*([^\s]+)", text, re.MULTILINE).group(1)
    page = docs_support.software_citation()
    assert f"doi     = {{{doi}}}" in page
    assert f"version = {{{version}}}" in page
    # Accented names are escaped for classic BibTeX, and read plainly in APA.
    assert 'J{\\"a}ger, Lena' in page and "Jäger, L." in page


def test_an_embedded_figure_cannot_leave_its_attribute():
    # The JSON is an attribute, not an inline script, which Material's
    # instant navigation would re-run as JavaScript.
    import html
    import json

    import plotly.graph_objects as go

    name = '"></div><script>x</script><b>x</b>'
    fig = go.Figure(go.Scatter(x=[1], y=[1], name=name))
    fig.update_layout(width=400, height=300)
    page = docs_support.embed(fig)
    assert "<script" not in page
    assert 'data-width="400" data-height="300"' in page
    found = re.search(r'data-figure="([^"]*)"', page)
    assert json.loads(html.unescape(found.group(1)))["data"][0]["name"] == name


def test_the_homepage_replay_starts_paused_and_highlights_the_current_word():
    import html
    import json

    page = docs_support.first_sentence_replay()
    payload = json.loads(
        html.unescape(re.search(r'data-figure="([^"]*)"', page).group(1))
    )
    assert payload["layout"]["meta"]["scanpath_autoplay"] is False
    assert payload["layout"]["dragmode"] is False
    for axis in ("xaxis", "yaxis"):
        assert payload["layout"][axis]["fixedrange"] is True
    assert any(trace.get("name") == "Current word" for trace in payload["data"])


def test_an_embedded_replay_carries_the_replay_player():
    # The Gallery's ▶ Play keeps real time on the app's own player —
    # figures.js runs it against the drawn plot — and a static figure has none.
    import html
    import json

    from scanpath_studio import api
    from scanpath_studio.figures.plots import animation_player_post_script, replay_page

    words, fixations = api.load_sample_data(names="canonical")
    pid, tid = api.list_trials(words, fixations).iloc[0]
    replay = api.animate_scanpath(
        words, fixations, pid, tid, fixation_index_range=(1, 5)
    )
    static = api.plot_scanpath(words, fixations, pid, tid, fixation_index_range=(1, 5))

    def payload(fig) -> dict:
        page = docs_support.embed(fig)
        found = re.search(r'data-figure="([^"]*)"', page)
        return json.loads(html.unescape(found.group(1)))

    # The spec leaves the frames out; the script ahead of the player
    # rebuilds them (`plots.replay_page`).
    assert payload(replay)["player"].endswith(animation_player_post_script(replay))
    assert payload(replay)["player"] == replay_page(replay)[1]
    assert "frames" not in payload(replay)
    assert "player" not in payload(static)
    # The page draws a figure before it is on screen, so a replay waits for ▶.
    assert replay.layout.meta["scanpath_autoplay"] is True
    assert payload(replay)["layout"]["meta"]["scanpath_autoplay"] is False


def _names_by_field(table: str) -> dict[str, list[str]]:
    """Each mapping key of a rendered table, with the names in its own row."""
    return {
        key: re.findall(r"`([^`]+)`", names)
        for key, names in re.findall(r"<br>`(\w+)` \| [^|]+ \| (.*) \|", table)
    }


def test_the_column_names_page_lists_every_name_the_import_tries():
    from scanpath_studio.dataio.data import FIX_OPTIONAL_FIELDS
    from scanpath_studio.dataio.data_fields import FIELDS
    from scanpath_studio.dataio.metadata import ID_CANDIDATES

    page = (ROOT / "docs/guides/loading-data/column-names.md").read_text("utf-8")
    groups = re.findall(r'column_names_table\("(\w+)"\)', page)
    tables = {group: docs_support.column_names_table(group) for group in groups}
    for table, fields in FIELDS.items():
        listed = _names_by_field(tables["shared"] + tables["measures"] + tables[table])
        for field in fields:
            assert set(field.candidates) <= set(listed[field.key]), (table, field.key)
    for names in ID_CANDIDATES.values():
        assert all(f"`{name}`" in tables["metadata"] for name in names)
    for source, _name, _kind, category in FIX_OPTIONAL_FIELDS:
        if category == "fixation":
            assert f"`{source}`" in tables["extra_fixations"]


def test_the_column_names_page_lists_the_names_with_rules_of_their_own():
    fixations = _names_by_field(docs_support.column_names_table("fixations"))
    words = _names_by_field(docs_support.column_names_table("words"))
    assert fixations["timestamp"][-1] == "timestamp"
    assert fixations["duration"][-3:] == ["length", "count_in_trial", "start_time"]
    assert words["word_id"][0] == fixations["word_id"][0] == "word_key"


def test_the_first_extra_fixation_column_listed_is_the_one_read():
    from scanpath_studio.dataio.data import FIX_OPTIONAL_FIELDS, _apply_optional_fields

    rows = docs_support.column_names_table("extra_fixations").splitlines()
    pass_names = next(row for row in rows if row.startswith("| Reading pass |"))
    names = re.findall(r"`([^`]+)`", pass_names)
    assert len(names) > 1
    source = pd.DataFrame({name: [place] for place, name in enumerate(names)})
    read = pd.DataFrame(index=source.index)
    _apply_optional_fields(read, source, FIX_OPTIONAL_FIELDS, None, {})
    assert read["pass_index"].tolist() == [0]


def test_a_field_missing_from_the_import_screen_says_so():
    shared = docs_support.column_names_table("shared")
    fixations = docs_support.column_names_table("fixations")
    (canvas,) = [row for row in shared.splitlines() if "`canvas_width` |" in row]
    (screen,) = [row for row in shared.splitlines() if "<br>`screen_index` |" in row]
    (clock,) = [r for r in fixations.splitlines() if "<br>`screen_timestamp` |" in r]
    assert "not on the import screen" in canvas
    assert "for Raw gaze only" in screen
    assert "command line only" in clock


def test_a_field_that_can_stand_in_for_another_is_marked_so():
    fixations = docs_support.column_names_table("fixations")
    words = docs_support.column_names_table("words")
    assert "<br>`x` | One set |" in fixations
    assert "<br>`word_id` | One set |" in fixations
    assert "<br>`duration` | No |" in fixations
    assert "<br>`word_id` | Yes |" in words
    assert "<br>`left` | One set |" in words
