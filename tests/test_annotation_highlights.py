"""Flags and tags as highlights: the *Flagged* and *Tagged* fixation rules and
the *Flagged words* and *Tagged words* highlights, on every surface."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import scanpath_studio.api as sps
from scanpath_studio import cli
from scanpath_studio.dataio import annotation_highlights
from scanpath_studio.dataio.item_annotations import (
    FLAGGED_COLUMN,
    TAGS_COLUMN,
    highlighted_kinds,
    tagged_rows,
)
from scanpath_studio.figures import export, settings_kinds
from scanpath_studio.figures.code_snippet import (
    SnippetSource,
    cli_snippet,
    kept_columns,
    python_snippet,
)
from scanpath_studio.figures.plots import highlighted_words
from scanpath_studio.figures.view_request import ViewRequest
from scanpath_studio.ui import controls, data_panel, tabs
from tests.conftest import APP_SCRIPT, editor_key

FLAGGED = {"flagged": {"mode": "Highlight"}}
TAGGED = {"tagged": {"mode": "Highlight", "tags": ["Target"]}}


def _words() -> pd.DataFrame:
    """Three words for each of two readers."""
    return pd.DataFrame(
        [
            (p, f"{p}_t1", i, text, 100.0 * i, 100.0, 80.0, 40.0)
            for p in ("p1", "p2")
            for i, text in enumerate(("The", "cat", "sat"), start=1)
        ],
        columns=[
            "participant_id",
            "trial_id",
            "word_id",
            "text",
            "x",
            "y",
            "width",
            "height",
        ],
    )


def _fixations() -> pd.DataFrame:
    """Four fixations for each reader, one every 70 px."""
    return pd.DataFrame(
        [
            (p, f"{p}_t1", i, i, 70.0 * i + 40, 120.0, 100.0 * i, 200.0)
            for p in ("p1", "p2")
            for i in (1, 2, 3, 4)
        ],
        columns=[
            "participant_id",
            "trial_id",
            "fixation_id",
            "order_in_trial",
            "x",
            "y",
            "timestamp_ms",
            "duration_ms",
        ],
    )


#: p1's 2nd fixation is flagged, its 3rd tagged; p2's 4th is flagged.
RECORDS = [
    {
        "participant_id": "p1",
        "trial_id": "p1_t1",
        "fixations": [
            {"fixation_id": "2", "flagged": True, "tags": []},
            {"fixation_id": "3", "flagged": False, "tags": ["Target", "Other"]},
        ],
        "words": [
            {"word_id": "1", "flagged": True, "tags": []},
            {"word_id": "3", "flagged": False, "tags": ["Other"]},
        ],
    },
    {
        "participant_id": "p2",
        "trial_id": "p2_t1",
        "fixations": [{"fixation_id": "4", "flagged": True, "tags": []}],
    },
]


@pytest.fixture
def annotated() -> tuple[pd.DataFrame, pd.DataFrame]:
    return sps.add_annotations(_words(), _fixations(), RECORDS)


def _marked_x(fig, name: str) -> list[float]:
    """Where the highlight markers called ``name`` are."""
    return [
        float(x)
        for trace in fig.data
        if name in str(trace.name)
        for x in np.atleast_1d(trace.x)
        if x is not None
    ]


# ---------------------------------------------------------------------------
# The tables
# ---------------------------------------------------------------------------


def test_add_annotations_marks_the_annotated_rows_and_leaves_its_input():
    words, fixations = _words(), _fixations()
    with_words, with_fixations = sps.add_annotations(words, fixations, RECORDS)
    flagged = with_fixations[with_fixations[FLAGGED_COLUMN]]
    assert flagged[["participant_id", "fixation_id"]].to_numpy().tolist() == [
        ["p1", 2],
        ["p2", 4],
    ]
    assert with_words[TAGS_COLUMN].tolist() == ["", "", "Other", "", "", ""]
    assert FLAGGED_COLUMN not in words
    assert FLAGGED_COLUMN not in fixations


def test_tables_with_no_annotation_still_get_the_columns():
    """So a recipe that names them draws a trial with none."""
    words, fixations = sps.add_annotations(_words(), _fixations(), [])
    assert not words[FLAGGED_COLUMN].any()
    assert fixations[TAGS_COLUMN].eq("").all()


def test_a_tag_is_matched_whole():
    frame = pd.DataFrame({TAGS_COLUMN: ["Target", "Targets; b", "b; Target", ""]})
    assert tagged_rows(frame, ["Target"]).tolist() == [True, False, True, False]
    assert tagged_rows(frame, []).tolist() == [True, True, True, False]


def test_the_settings_say_which_table_they_read_annotations_of():
    assert highlighted_kinds({"fixation_flags": {"short": {"mode": "Hide"}}}) == set()
    assert highlighted_kinds({"fixation_flags": FLAGGED}) == {"fixations"}
    assert highlighted_kinds({"style_b": {"fixation_flags": TAGGED}}) == {"fixations"}
    assert highlighted_kinds({"highlight_column": TAGS_COLUMN}) == {"words"}


# ---------------------------------------------------------------------------
# The figures
# ---------------------------------------------------------------------------


def test_the_figure_marks_flagged_and_tagged_fixations(annotated):
    fig = sps.plot_scanpath(
        *annotated, "p1", "p1_t1", fixation_flags={**FLAGGED, **TAGGED}
    )
    assert _marked_x(fig, "Flagged") == [180.0]
    assert _marked_x(fig, "Tagged") == [250.0]


def test_a_tag_no_fixation_has_marks_none(annotated):
    flags = {"tagged": {"mode": "Highlight", "tags": ["Missing"]}}
    fig = sps.plot_scanpath(*annotated, "p1", "p1_t1", fixation_flags=flags)
    assert _marked_x(fig, "Tagged") == []


def test_flagged_fixations_can_be_hidden(annotated):
    fig = sps.plot_scanpath(
        *annotated, "p1", "p1_t1", fixation_flags={"flagged": {"mode": "Hide"}}
    )
    assert 180.0 not in _marked_x(fig, "Fixations")
    assert 250.0 in _marked_x(fig, "Fixations")


def test_a_replay_leaves_out_hidden_flagged_fixations(annotated):
    shown = sps.animate_scanpath(*annotated, "p1", "p1_t1")
    hidden = sps.animate_scanpath(
        *annotated, "p1", "p1_t1", fixation_flags={"flagged": {"mode": "Hide"}}
    )
    assert json.dumps(hidden.to_plotly_json(), default=str) != json.dumps(
        shown.to_plotly_json(), default=str
    )


def test_each_compared_reading_marks_its_own_annotations(annotated):
    pair = (("p1", "p1_t1"), ("p2", "p2_t1"))
    both = sps.compare_scanpaths(*annotated, *pair, fixation_flags=FLAGGED)
    assert sorted(_marked_x(both, "Flagged")) == [180.0, 320.0]
    only_b = sps.compare_scanpaths(
        *annotated, *pair, style_b={"fixation_flags": FLAGGED}
    )
    assert _marked_x(only_b, "Flagged") == [320.0]


def test_the_word_highlight_marks_flagged_or_tagged_words(annotated):
    words = annotated[0].query("participant_id == 'p1'")
    assert highlighted_words(words, FLAGGED_COLUMN).tolist() == [True, False, False]
    assert highlighted_words(words, TAGS_COLUMN).tolist() == [False, False, True]
    assert not highlighted_words(words, TAGS_COLUMN, ["Target"]).any()
    fig = sps.plot_scanpath(
        *annotated,
        "p1",
        "p1_t1",
        highlight_column=TAGS_COLUMN,
        highlight_tags=["Other"],
        critical_span_style="Mark border",
    )
    notes = [str(a.text) for a in fig.layout.annotations]
    assert any("tagged words" in note and "Other" in note for note in notes)


@pytest.mark.parametrize(
    "option", [{"fixation_flags": FLAGGED}, {"highlight_column": FLAGGED_COLUMN}]
)
def test_a_highlight_of_annotations_the_tables_lack_says_how_to_add_them(option):
    with pytest.raises(ValueError, match="add_annotations"):
        sps.plot_scanpath(_words(), _fixations(), "p1", "p1_t1", **option)


@pytest.mark.parametrize(
    "option",
    [
        {"style_b": {"fixation_flags": FLAGGED}},
        {
            "extra_scanpaths": [
                sps.CompareScanpath(
                    trial=("p1", "p1_t1"), style={"fixation_flags": TAGGED}
                )
            ]
        },
    ],
)
def test_a_compared_readings_own_rule_needs_the_columns_too(option):
    pair = (("p1", "p1_t1"), ("p2", "p2_t1"))
    with pytest.raises(ValueError, match="add_annotations"):
        sps.compare_scanpaths(_words(), _fixations(), *pair, **option)


@pytest.mark.parametrize(
    "option",
    [
        {"trial_b": ("p2", "p2_t1"), "fixation_flags_b": FLAGGED},
        {
            "trial_b": ("p2", "p2_t1"),
            "extra_scanpaths": [
                sps.CompareScanpath(trial=("p1", "p1_t1"), fixation_flags=TAGGED)
            ],
        },
    ],
)
def test_a_replayed_readings_own_rule_needs_the_columns_too(option):
    with pytest.raises(ValueError, match="add_annotations"):
        sps.animate_scanpath(_words(), _fixations(), "p1", "p1_t1", **option)


@pytest.mark.parametrize(
    "settings",
    [{"style_b": {"fixation_flags": FLAGGED}}, {"fixation_flags_b": FLAGGED}],
)
def test_a_rule_of_scanpath_b_alone_reads_the_annotations(settings):
    assert highlighted_kinds(settings) == {"fixations"}


def test_one_tag_can_be_given_as_text(annotated):
    flags = {"tagged": {"mode": "Highlight", "tags": "Target"}}
    fig = sps.plot_scanpath(*annotated, "p1", "p1_t1", fixation_flags=flags)
    assert _marked_x(fig, "Tagged") == [250.0]
    assert highlighted_words(annotated[0], TAGS_COLUMN, "Other").sum() == 1


# ---------------------------------------------------------------------------
# The command line, the code and the bundle
# ---------------------------------------------------------------------------


@pytest.fixture
def files(tmp_path) -> dict[str, Path]:
    paths = {n: tmp_path / n for n in ("words.csv", "fixations.csv", "notes.json")}
    _words().to_csv(paths["words.csv"], index=False)
    _fixations().to_csv(paths["fixations.csv"], index=False)
    paths["notes.json"].write_text(json.dumps(RECORDS), encoding="utf-8")
    return paths


def _render(monkeypatch, tmp_path, argv: list[str]):
    """The figure `scanpath-studio render` draws for ``argv``."""
    drawn = []
    monkeypatch.setattr(sps, "save_figure", lambda fig, *a, **k: drawn.append(fig))
    cli.main(["render", *argv, "-o", str(tmp_path / "out.html")])
    return drawn[0]


def test_the_command_line_reads_an_annotations_file(files, tmp_path, monkeypatch):
    tables = ["--words", str(files["words.csv"])]
    tables += ["--fixations", str(files["fixations.csv"]), "-p", "p1"]
    fig = _render(
        monkeypatch,
        tmp_path,
        [
            *tables,
            *("--annotations", str(files["notes.json"])),
            *("--fixation-flags", "flagged=highlight"),
            *("--fixation-flags", "tagged=highlight,tags=Missing|Target"),
        ],
    )
    assert _marked_x(fig, "Flagged") == [180.0]
    assert _marked_x(fig, "Tagged") == [250.0]


def test_the_command_highlights_the_chosen_tags(files, tmp_path, monkeypatch):
    """The command the app writes for tagged words, run."""
    highlight = {"highlight_column": TAGS_COLUMN, "highlight_tags": ["Target"]}
    state = ViewRequest(participant="p1", trial="p1_t1", settings=highlight)
    written = cli_snippet(SnippetSource(kind="demo"), state)[0]
    assert "--highlight-tags Target" in written
    given = []
    build = sps.make_scanpath_figure

    def capture(*args, settings, **kwargs):
        given.append(settings)
        return build(*args, settings=settings, **kwargs)

    monkeypatch.setattr(sps, "make_scanpath_figure", capture)
    argv = ["render", "--words", str(files["words.csv"]), "-p", "p1"]
    argv += ["--fixations", str(files["fixations.csv"])]
    argv += ["--annotations", str(files["notes.json"])]
    argv += ["--highlight-column", TAGS_COLUMN, "--highlight-tags", "Target"]
    cli.main([*argv, "-o", str(tmp_path / "out.html")])
    assert list(given[0].highlight_tags) == ["Target"]


def test_an_unreadable_annotations_file_is_named(files, tmp_path):
    with pytest.raises(SystemExit, match="--annotations"):
        cli.main(
            [
                *("render", "--words", str(files["words.csv"])),
                *("--fixations", str(files["fixations.csv"])),
                *("--annotations", str(tmp_path / "none.json"), "-o", "x.html"),
            ]
        )


def test_the_code_loads_the_annotations_a_highlight_reads():
    source = SnippetSource(kind="demo")
    state = ViewRequest(
        participant="p1", trial="p1_t1", settings={"fixation_flags": FLAGGED}
    )
    assert "sps.add_annotations(words, fixations," in python_snippet(source, state)
    assert "--annotations annotations.json" in cli_snippet(source, state)[0]
    plain = ViewRequest(participant="p1", trial="p1_t1", settings={})
    assert "annotations" not in python_snippet(source, plain)
    assert "--annotations" not in cli_snippet(source, plain)[0]


def test_the_code_does_not_ask_the_loader_for_the_annotation_columns():
    """They are not in the dataset's files, so keeping them would fail."""
    assert kept_columns({"highlight_column": TAGS_COLUMN}) == []


@pytest.mark.parametrize("written", [True, False])
def test_the_bundles_figures_mark_annotations_the_bundle_may_leave_out(
    written, tmp_path, monkeypatch
):
    drawn = []
    build = export.make_scanpath_figure

    def capture(*args, **kwargs):
        drawn.append(build(*args, **kwargs))
        return drawn[-1]

    monkeypatch.setattr(export, "make_scanpath_figure", capture)
    out = tmp_path / "bundle.zip"
    sps.export_bundle(
        _words(),
        _fixations(),
        out,
        options=sps.ExportOptions(
            include_png=False,
            include_svg=False,
            include_html=True,
            include_fixations=True,
            include_annotations=written,
        ),
        annotations=RECORDS,
        fixation_flags=FLAGGED,
        highlight_column=FLAGGED_COLUMN,
    )
    assert [_marked_x(fig, "Flagged") for fig in drawn] == [[180.0], [320.0]]
    with zipfile.ZipFile(out) as bundle:
        names = bundle.namelist()
        table = next(n for n in names if n.endswith(".csv") and "fix" in n)
        header = bundle.read(table).decode("utf-8-sig").splitlines()[0]
        readme = bundle.read(next(n for n in names if n.endswith("README.md")))
    assert any(n.endswith("annotations.json") for n in names) is written
    assert (FLAGGED_COLUMN in header) is written
    assert (b"which this bundle leaves out" in readme) is not written


# ---------------------------------------------------------------------------
# The app
# ---------------------------------------------------------------------------


FLAG, TAG = "flagged", "tagged"


@pytest.mark.parametrize(
    ("kind", "state", "drawn"),
    [
        ("fixations", {}, set()),
        ("fixations", {"global_fixclass_tagged_mode": "Highlight"}, {TAG}),
        ("fixations", {"global_fixclass_flagged_mode": "Hide"}, {FLAG, TAG}),
        (
            "fixations",
            {
                "global_fixclass_tagged_mode": "Highlight",
                "global_fixclass_tagged_tags": ["Other"],
            },
            set(),
        ),
        ("words", {"global_highlight_column": FLAGGED_COLUMN}, {FLAG}),
        ("words", {"global_highlight_column": TAGS_COLUMN}, {TAG}),
        # Mark text draws nothing without the text, so the outline stays.
        (
            "words",
            {
                "global_highlight_column": FLAGGED_COLUMN,
                "global_show_word_labels": False,
            },
            set(),
        ),
    ],
)
def test_the_page_drops_only_the_outlines_the_figure_draws(
    kind, state, drawn, monkeypatch
):
    session = {"global_critical_span_style": "Mark text", **state}
    monkeypatch.setattr(annotation_highlights.st, "session_state", session)
    mark = {"flagged": True, "tags": ["Target"]}
    assert annotation_highlights.drawn_parts(kind, mark) == drawn


def test_the_joined_columns_are_no_choice_of_field(annotated):
    """They come and go with a highlight, so a field picked from them would
    be lost."""
    words, fixations = annotated
    assert TAGS_COLUMN not in controls.color_field_options(fixations)
    joined = {FLAGGED_COLUMN, TAGS_COLUMN}
    assert not joined & {*controls.hover_field_options(fixations)}
    assert not joined & {*tabs._stimulus_field_candidates(words)[0]}


def test_another_datasets_reading_offers_no_annotation_rule(annotated, monkeypatch):
    monkeypatch.setattr(
        annotation_highlights, "annotated_with", lambda _kind: {FLAG, TAG}
    )

    def offered(fixations, **options) -> set[str]:
        rules = controls._available_fixation_rules(fixations, has_words=True, **options)
        return rules & {FLAG, TAG}

    assert offered(_fixations()) == {FLAG, TAG}
    assert offered(_fixations(), foreign=True) == set()
    # Its own table can carry the columns, from an export bundle.
    assert offered(annotated[1], foreign=True) == {FLAG, TAG}


def test_a_rule_with_nothing_to_read_is_off_in_the_figure(monkeypatch):
    """Its control is greyed out, so a mode left on it must not label the
    figure or reach the code."""
    monkeypatch.setattr(annotation_highlights, "annotated_with", lambda _kind: {TAG})
    flags = {rule: {"mode": "Hide"} for rule in (FLAG, TAG, "short")}

    def hidden(**options) -> set[str]:
        read = annotation_highlights.without_idle_rules(flags, _fixations(), **options)
        return {rule for rule, look in read.items() if look["mode"] == "Hide"}

    assert hidden() == {TAG, "short"}
    assert hidden(foreign=True) == {"short"}


def test_hiding_flagged_fixations_labels_no_figure_without_flags(figures):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state["global_fixclass_flagged_mode"] = "Hide"
    at.run()
    assert not at.exception, at.exception
    # The choice is kept for when a fixation is flagged.
    assert at.session_state["global_fixclass_flagged_mode"] == "Hide"
    assert "fixations hidden" not in figures[-1].to_json()
    _annotate_shown_reading(at)
    at.run()
    assert "fixations hidden" in figures[-1].to_json()


@pytest.mark.parametrize("stored", [[1, None], [["x"]], "Review"])
def test_stored_tags_are_read_as_a_list_of_text(stored):
    value = settings_kinds.sanitize_session_value("global_highlight_tags", stored)
    assert all(isinstance(tag, str) for tag in value)


def test_stored_tags_that_are_no_list_are_refused():
    with pytest.raises(TypeError, match="tags"):
        settings_kinds.sanitize_session_value("global_highlight_tags", {"a": 1})


@pytest.fixture
def figures(monkeypatch) -> list:
    """The figures the app draws."""
    drawn = []
    render_chart = tabs.render_true_scale_chart

    def capture(fig, **kwargs):
        drawn.append(fig)
        return render_chart(fig, **kwargs)

    monkeypatch.setattr(tabs, "render_true_scale_chart", capture)
    return drawn


def _annotate_shown_reading(at: AppTest) -> None:
    """Flag the reading's 3rd fixation, and tag its 5th *Target*."""
    from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY

    shown = at.session_state["_share_selection"]
    key = (shown["participant_id"], shown["trial_id"])
    marks = [
        {"fixation_id": "3", "eye": None, "flagged": True, "tags": []},
        {"fixation_id": "5", "eye": None, "flagged": False, "tags": ["Target"]},
    ]
    entry = {"star": False, "tags": [], "note": "", "fixations": marks}
    at.session_state[ANNOTATIONS_STATE_KEY] = {key: entry}


@pytest.mark.timeout(240)
def test_the_rules_wait_for_an_annotation_and_then_mark_it(figures, monkeypatch):
    marked = []
    marked_rows = data_panel._marked_rows

    def capture(kind, items, reading):
        marked.append((kind, marked_rows(kind, items, reading)))
        return marked[-1][1]

    monkeypatch.setattr(data_panel, "_marked_rows", capture)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=90).run()
    assert not at.exception

    def mode(rule: str):
        return at.selectbox(key=editor_key(at, f"global_fixclass_{rule}_mode"))

    assert mode("flagged").disabled
    assert mode("tagged").disabled
    _annotate_shown_reading(at)
    at.run()
    assert not mode("flagged").disabled
    assert _marked_x(figures[-1], "Flagged") == []
    mode("flagged").set_value("Highlight").run()
    mode("tagged").set_value("Highlight").run()
    assert not at.exception
    assert len(_marked_x(figures[-1], "Flagged")) == 1
    assert len(_marked_x(figures[-1], "Tagged")) == 1
    # The page's own dashed outline goes from what the figure marks.
    fixations = [rows for kind, rows in marked if kind == "fixations"][-1]
    assert fixations["flagged_drawn"] == fixations["flagged"] != []
    assert fixations["tagged_drawn"] == fixations["tagged"] != []
    tags = at.multiselect(key=editor_key(at, "global_fixclass_tagged_tags"))
    assert "Target" in tags.options
    tags.set_value(["To exclude"]).run()
    assert not at.exception
    assert _marked_x(figures[-1], "Tagged") == []
