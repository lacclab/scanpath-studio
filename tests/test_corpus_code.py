"""The two snippets below each corpus chart rebuild that chart from its download."""

from __future__ import annotations

import io
import json
import runpy
import shlex
import zipfile

import numpy as np
import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio import api, cli
from scanpath_studio.figures.corpus_code import Chart, chart_archive
from scanpath_studio.figures.corpus_figures import CORPUS_COLUMNS
from scanpath_studio.shared.citation import file_metadata

_COLORS = ("#115577", "#773311")
_READERS = ["001", "NA"]


def _charts():
    """Use the columns a chart can actually see, including missing values."""
    data = pd.DataFrame({"word_id": [1, 2, 3], "value": [1.25, 2.5, 3.75]})
    yield Chart(
        pd.DataFrame({"series": _READERS, "value": [0.6, 0.4], "sd": [0.2, None]}),
        kind="overview",
        highlight_rank=2,
        overview_spread="sd",
        as_percent=True,
        colors=_COLORS,
        chart_title="Leser*innen",
        y_axis_title_position="above",
        canvas_width=945,
        base_font_size=16,
        font_family="Arial",
        axis_lines=True,
    )
    yield Chart(
        pd.DataFrame({"series": _READERS, "value": [0.6, 0.4], "sd": [0.2, None]}),
        kind="ranked",
        highlight_rank=2,
        overview_spread="sd",
        as_percent=True,
        row_label="Participants",
        colors=_COLORS,
        error_bar_width=2,
    )
    yield Chart(
        pd.DataFrame({"series": _READERS, "value": [120, 150], "error": [4.5, None]}),
        kind="means",
        spread_label="SEM",
        colors=_COLORS,
        error_bar_thickness=3,
    )
    yield Chart(
        data.assign(
            series="cohort",
            lo=[1.0, 2.0, 3.0],
            hi=[2.0, 3.0, 4.0],
            enough=[True, False, True],
        ),
        kind="profile",
        subject="Reader's text",
        spread_label="95% CI",
        aggregate="median",
        colors=_COLORS,
        x_range=(1, 3),
        y_range=(-0.00001, 5),
        marker_size=8,
        legend={"position": "top-right-inside", "arrangement": "stacked", "size": 14},
    )
    yield Chart(
        {"one": np.array([1.5, 3.0]), "two": np.array([1.9, 4.0])},
        kind="distribution",
        distribution_kind="box",
        colors=_COLORS,
    )
    yield Chart(
        data.assign(diff=[-1, 2, 0]),
        kind="difference",
        group_labels=["-L'Équipe", "组 B"],
        colors=_COLORS,
    )
    yield Chart(
        data.assign(feature=["A", "B", "B"]),
        kind="feature",
        categorical=True,
        feature_label="Part of speech",
        colors=_COLORS,
    )
    yield Chart(
        pd.DataFrame(
            {
                "trial_index": [3, 1, 3, 1],
                "value": [120.0, 100.0, 127.0, 99.0],
                "sem": [15.0, 10.0, None, None],
                "participant_id": ["", None, "001", "001"],
            }
        ),
        kind="trend",
        chart_title="TFD by trial order — O'Brien $5",
        x_axis_title="Trial order",
        measure_label="Total fixation duration (ms)",
    )
    yield Chart(data.assign(x=[2, 4, 5]), kind="time", x_axis_title="Fixation number")
    yield Chart(data.assign(skip_rate=[0.1, 0.2, 0.3]), kind="rates")
    yield Chart(
        data.assign(group=["A", "A", "B"], value=[0.0, np.nan, 3.75]),
        kind="matrix",
        series_col="group",
        group_labels=["B", "A"],
        row_label="Group",
        colorscale="Viridis",
    )
    yield Chart(
        pd.DataFrame(
            {
                "participant_id": ["001", "001", "", None, None],
                "word_id": [1, 3, 1, 2, 3],
                "value": [1.0, 2.0, 1.0, None, 2.0],
            }
        ),
        kind="readers",
    )
    yield Chart(
        pd.DataFrame(
            {"duration_ms": [113.0, 95.0, 123.0], "saccade_amplitude": [1.0, 2.0, 4.0]}
        ),
        kind="density",
    )
    yield Chart(
        pd.DataFrame(
            {"trial_id": _READERS, "progressive": [8, 3], "regressive": [1, 2]}
        ),
        kind="progression",
    )
    yield Chart(data, kind="landing")
    yield Chart(
        pd.DataFrame(
            {"measure": ["FFD", "FFD"], "group": _READERS, "value": [120.0, 150.0]}
        ),
        kind="bars",
        aggregate="median",
    )
    yield Chart(
        data.assign(
            x=[10, 120, 220], y=50, width=96, height=24, text=["one", "two", "three"]
        ),
        kind="stimulus",
        stimulus_settings={
            "canvas_height": 345,
            "representative_reading": ["001", "02"],
            "redact_text": True,
            "show_text": True,
        },
    )


_CHARTS = {chart.options["kind"]: chart for chart in _charts()}
#: A kind drawn another way.
_VARIANTS = {
    "feature, mean line": Chart(
        pd.DataFrame({"feature": [2, 2, 2, 3, 3, 3], "value": [1.0, 2, 3, 4, 5, 9]}),
        kind="feature",
        feature_line="mean",
        feature_jitter=True,
        feature_label="Word length (letters)",
        trend_line_width=4,
        colors=_COLORS,
    )
}


@pytest.mark.parametrize("kind", [*CORPUS_COLUMNS, *_VARIANTS])
def test_download_and_both_commands_reproduce_the_same_figure(
    kind, tmp_path, monkeypatch
):
    chart = {**_CHARTS, **_VARIANTS}[kind]
    expected = json.loads(chart.draw().to_json())
    monkeypatch.chdir(tmp_path)
    table = tmp_path / "chart.parquet"
    payload = chart.download()
    code = chart.code(table.name)
    with zipfile.ZipFile(
        io.BytesIO(chart_archive(table.name, payload, code))
    ) as archive:
        assert set(archive.namelist()) == {"chart.py", "chart.sh", table.name}
        assert archive.read("chart.py").decode().strip() == code.python
        assert archive.read("chart.sh").decode().strip() == code.cli
        assert archive.read(table.name) == payload
        for file in archive.namelist():
            (tmp_path / file).write_bytes(archive.read(file))
    rendered = []

    def capture(fig, path):
        rendered.append((json.loads(fig.to_json()), str(path)))
        return path

    monkeypatch.setattr(api, "save_figure", capture)
    monkeypatch.setattr(sps, "save_figure", capture)
    runpy.run_path("chart.py")
    argv = shlex.split(code.cli.split("\n", 1)[1].replace("\\\n", " "))
    assert argv[:2] == ["scanpath-studio", "corpus"]
    cli.corpus(argv[2:])
    assert rendered == [(expected, "chart.html")] * 2


def test_trend_keeps_filtered_gaps_in_the_mean_and_individual_traces():
    fig = _CHARTS["trend"].draw()
    assert len(fig.data) == 3
    assert list(fig.data[0].x) == [1, 1, None, 3, 3]
    assert list(fig.data[0].y) == [110, 90, None, 135, 105]
    assert list(fig.data[1].x) == list(fig.data[2].x) == [1, None, 3]
    assert list(fig.data[1].y) == [100, None, 120]
    assert list(fig.data[2].y) == [99, None, 127]
    assert fig.data[2].name == "001"


@pytest.mark.parametrize(("kind", "axis"), [("trend", "trial_index"), ("time", "x")])
def test_empty_trend_explains_the_missing_data_unless_the_title_is_hidden(kind, axis):
    table = pd.DataFrame(columns=[axis, "value"])
    fig = api.plot_corpus_figure(table, kind=kind, chart_title="TFD")
    assert fig.layout.title.text == "TFD (no data)"
    hidden = api.plot_corpus_figure(table, kind=kind, chart_title="")
    assert hidden.layout.title.text is None


def test_trend_never_connects_one_participant_to_the_next(tmp_path):
    table = pd.DataFrame(
        {
            "participant_id": ["001", "001", "NA", "NA"],
            "trial_index": [1, 2, 1, 2],
            "value": [110, 130, 120, 150],
        }
    )
    single = api.plot_corpus_figure(table.iloc[:2], kind="trend")
    # No SEM in the table, no band in the figure.
    (line,) = single.data
    assert list(line.y) == [110, 130]
    with pytest.raises(ValueError, match="group summary rows"):
        api.plot_corpus_figure(table, kind="trend")
    source = tmp_path / "readers.csv"
    table.to_csv(source, index=False)
    target = tmp_path / "readers.html"
    with pytest.raises(SystemExit, match="group summary rows"):
        cli.corpus(["--input", str(source), "--kind", "trend", "-o", str(target)])
    assert not target.exists()


def test_cohort_overlay_breaks_at_a_word_missing_for_all_readers():
    fig = _CHARTS["readers"].draw()
    assert len(fig.data) == 2
    assert list(fig.data[0].x) == [1, 2, 3]
    assert pd.isna(fig.data[0].y[1])
    assert list(fig.data[1].x) == [1, 3]


def test_download_includes_only_citation_metadata_and_leaves_the_input_alone():
    table = pd.DataFrame({"trial_index": [1], "value": [120]})
    table.attrs["source"] = "private recording"
    data = Chart(table, kind="trend").download()
    assert pd.read_parquet(io.BytesIO(data)).attrs == file_metadata()
    assert b"private recording" not in data
    assert table.attrs == {"source": "private recording"}


def test_distribution_download_depends_on_the_ordered_groups_and_their_values():
    def prepare(name, array):
        return Chart({name: array}, kind="distribution").download_input()

    values = np.arange(12, dtype=float)[::2]
    filename, payload = prepare("A", values)
    assert callable(payload)
    assert filename == prepare("A", values.copy())[0]
    assert filename != prepare("A", values[::-1])[0]
    assert filename != prepare("B", values)[0]
    code = Chart({"A": values}, kind="distribution").code(filename)
    with zipfile.ZipFile(io.BytesIO(chart_archive(filename, payload, code))) as archive:
        assert archive.read(filename) == payload()
        table = pd.read_parquet(io.BytesIO(archive.read(filename)))
    assert table["value"].tolist() == list(values)
    assert table["series"].unique().tolist() == ["A"]


def test_viewing_distribution_code_never_stacks_observations(monkeypatch):
    from scanpath_studio.figures import corpus_code
    from tests.test_corpus_analysis_modes import _page

    def forbid_stack(*args):
        pytest.fail("Distribution values should be stacked only for a download")

    monkeypatch.setattr(corpus_code, "_stack_groups", forbid_stack)
    app = _page("groups_one_distributions")
    panel = next(e for e in app.expander if e.label == "Code for this chart")
    app.session_state[panel.proto.id.split("-", 2)[-1]] = True
    app.run()
    assert not app.exception
    assert "kind='distribution'" in app.code[-1].value
    language = next(w for w in app.segmented_control if w.label == "Code language")
    language.set_value("CLI").run()
    assert not app.exception and "--kind distribution" in app.code[-1].value


def test_redacted_download_masks_text_without_changing_the_table():
    chart = _CHARTS["stimulus"]
    masked = pd.read_parquet(io.BytesIO(chart.download()))
    assert not set(masked["text"]).intersection(chart.data["text"])
    assert chart.data["text"].tolist() == ["one", "two", "three"]


def test_required_trend_column_and_unknown_stimulus_options_are_reported():
    with pytest.raises(ValueError, match="trial_index"):
        api.plot_corpus_figure(pd.DataFrame({"value": [3]}), kind="trend")
    with pytest.raises(ValueError, match="Unknown stimulus settings"):
        api.plot_corpus_figure(
            _CHARTS["stimulus"].data,
            kind="stimulus",
            stimulus_settings={"image_path": "a.png"},
        )


def test_trend_csv_keeps_literal_participant_ids_out_of_the_summary(tmp_path):
    source = tmp_path / "trend.csv"
    source.write_text("trial_index,value,participant_id\n1,200,\n1,190,001\n1,210,NA\n")
    table = cli._corpus_table(str(source), "trend", "series")
    fig = api.plot_corpus_figure(table, kind="trend")
    assert list(fig.data[0].y) == [200]
    assert [trace.name for trace in fig.data[1:]] == ["001", "NA"]


def test_a_bookmarked_participant_chart_offers_both_scripts_on_demand(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from streamlit.util import calc_hash

    from tests.conftest import APP_SCRIPT

    calls = []
    download = Chart.download

    def track(chart):
        calls.append(chart.options["kind"])
        return download(chart)

    monkeypatch.setattr(Chart, "download", track)
    app = AppTest.from_file(APP_SCRIPT, default_timeout=60)
    app._page_hash = calc_hash("corpus-analysis")
    app.query_params.update(source="demo", corpus_subtab="Per participant")
    app.session_state["prdr_view"] = "Per-trial trend"
    app.run()
    assert not app.exception and not calls
    panel = next(e for e in app.expander if e.label == "Code for this chart")
    # AppTest has no method for opening a tracked expander.
    key = panel.proto.id.split("-", 2)[-1]
    app.session_state[key] = True
    app.run()
    assert not app.exception and calls == ["trend"]
    assert "kind='trend'" in app.code[-1].value
    assert any("Download code and data" in d.label for d in app.get("download_button"))
    language = next(w for w in app.segmented_control if w.label == "Code language")
    language.set_value("CLI").run()
    assert not app.exception
    assert (
        "scanpath-studio corpus" in app.code[-1].value
        and "--kind trend" in app.code[-1].value
    )
