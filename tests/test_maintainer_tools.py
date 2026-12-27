"""The benchmark and change verifier run on the files and options named by a maintainer."""

from __future__ import annotations

from pathlib import Path

import pytest

from benchmarks import computation_benchmark as bench
from scanpath_studio.figures.animation_export import chrome_available
from scripts import verify_change


def test_setting_proof_detects_a_dropped_share_option(monkeypatch, tmp_path):
    import json
    from urllib.parse import parse_qsl, urlencode

    from scanpath_studio.ui import url_state

    share = url_state._build_share_query

    def without_opacity(*args, **kwargs):
        query, notes = share(*args, **kwargs)
        return urlencode(
            [(k, v) for k, v in parse_qsl(query) if k != "fixation_opacity"]
        ), notes

    monkeypatch.setattr(url_state, "_build_share_query", without_opacity)
    args = ["--prove-option", "fixation_opacity", "--out-dir", str(tmp_path)]
    assert verify_change.main(args) == 1
    proof = json.loads((tmp_path / "proof.json").read_text())
    assert proof["observed"] == {"app": 0.55, "share": 0.7, "cli": 0.55, "api": 0.55}
    assert proof["link_value"] is None


def test_benchmark_reads_a_shared_cohort_in_each_files_format(tmp_path):
    words = tmp_path / "words.csv"
    words.write_text(
        "participant_id;trial_id;word_id;text;x;y;width;height\n"
        "word-only;1;1;A;1;2;3;4\n001;2;1;B;1;2;3;4\n002;3;1;C;1;2;3;4\n",
        encoding="utf-16",
    )
    fix = tmp_path / "fixations.txt"
    fix.write_text(
        "participant_id\ttrial_id\tx\ty\tduration_ms\n"
        "002\t3\t2\t4\t80\n001\t2\t3\t4\t90\nfix-only\t5\t4\t4\t100\n001\t2\t5\t4\t110\n"
    )
    w_col, f_col, selected = bench._cohort(words, fix, 1)
    assert selected == ["001"]
    w = bench.read_table(words, "words", w_col, selected)
    f = bench.read_table(fix, "fixations", f_col, selected)
    assert w["participant_id"].tolist() == ["001"]
    assert f["duration_ms"].tolist() == [90, 110]
    assert bench.read_table(words, "words", None, [])["text"].tolist() == [
        "A",
        "B",
        "C",
    ]


def test_post_stage_memory_distinguishes_released_and_retained_allocations(monkeypatch):
    memory = [100.0]
    monkeypatch.setattr(bench, "_rss_mib", lambda: memory[0])
    profiler = bench.Profiler()

    def transient():
        memory[0] += 32
        memory[0] -= 32

    def retained():
        memory[0] += 16

    profiler.run("transient", [], transient)
    profiler.run("retained", [], retained)
    assert [(m.rss_delta_mib, m.rss_after_mib) for m in profiler.measurements] == [
        (0, 100),
        (16, 116),
    ]


def test_verifier_keeps_an_earlier_render_when_this_command_only_lists(tmp_path):
    old = tmp_path / "cli.html"
    old.write_bytes(b"last good figure")
    _, ok, detail = verify_change._check_cli("--list-trials", tmp_path)
    assert not ok and "produced no figure" in detail
    assert old.read_bytes() == b"last good figure"


def test_verifier_passes_corpus_bookmarks_to_the_app(monkeypatch, tmp_path):
    def check_app(query, ui, options):
        assert query == {"corpus_group_by": "Participant", "corpus_spread": "SD"}
        assert not options
        return [("Corpus Analysis", True, ui)]

    monkeypatch.setattr(verify_change, "_check_app", check_app)
    args = ["--query", "corpus_group_by=Participant", "--query", "corpus_spread=SD"]
    args.extend(["--skip-cli", "--skip-api", "--out-dir", str(tmp_path)])
    assert verify_change.main(args) == 0


def test_verifier_rejects_an_unknown_link_option_without_booting_the_app(
    tmp_path, capsys
):
    with pytest.raises(SystemExit) as failure:
        verify_change.main(
            ["--query", "unknown_lab_option=blue", "--out-dir", str(tmp_path)]
        )
    assert failure.value.code == 2
    assert "unknown_lab_option" in capsys.readouterr().err


def test_paper_validation_uses_geometry_even_with_mapped_fixation_ids(
    monkeypatch, capsys
):
    from paper import paper_stats
    from scanpath_studio import api

    monkeypatch.setenv("SCANPATH_EXPERIMENTAL", "1")
    words, fix = api.load_sample_data(names="canonical")
    reader, trial = next(
        iter(api.list_trials(words, fix).itertuples(index=False, name=None))
    )
    # `paper_stats` keys words by reader, trial and word ID, which name one word
    # only within a screen, so this validates the reading's Paragraph screen.
    words, fix = (
        frame[
            (frame["participant_id"] == reader)
            & (frame["trial_id"] == trial)
            & (frame["screen_id"] == "Paragraph")
        ]
        for frame in (words, fix)
    )
    reference = api.compute_word_metrics(words, fix)
    from scanpath_studio.dataio import data

    raw = data.read_table(Path(data.__file__).parents[1] / "sample_data/ia.csv")
    raw = raw[
        (raw["participant_id"] == reader)
        & (raw["unique_trial_id"] == trial)
        & (raw["part"] == "Paragraph")
    ]
    paper_stats.validate(words, fix.assign(word_id=0), reference, raw, "geometry")
    out = capsys.readouterr().out
    assert "n=0 words" not in out and "r=nan" not in out


@pytest.mark.skipif(not chrome_available(), reason="needs Chrome to draw the figure")
def test_paper_positions_agree_with_the_reports_and_notice_a_change(
    tmp_path, monkeypatch
):
    import scanpath_studio as sps
    from paper import paper_positions as check

    monkeypatch.setattr(check, "OUTPUT", tmp_path)
    fixations = check.load_report("fixations.csv", "CURRENT_FIX_INDEX")
    areas = check.load_report("ia.csv", "IA_ID")
    assert "QA" not in {*fixations["part"], *areas["part"]}
    screen = ["participant_id", "unique_trial_id", "part"]
    name = tuple(fixations[screen].iloc[0])
    fixations = fixations.groupby(screen).get_group(name)
    areas = areas.groupby(screen).get_group(name)
    svg = check.draw(sps.load_sample_data(), *name)

    distances, edges = check.compare(svg, fixations, areas)
    assert len(distances) == len(fixations) > 0
    assert edges.shape == (len(areas), 4) and len(areas) > 0
    assert distances.max() < 0.02 and edges.max() < 0.02

    distances, edges = check.compare(
        svg,
        fixations.assign(CURRENT_FIX_X=fixations["CURRENT_FIX_X"] + 3),
        areas.assign(IA_TOP=areas["IA_TOP"] + 3),
    )
    assert distances == pytest.approx(3, abs=0.02)
    assert edges.max(axis=1) == pytest.approx(3, abs=0.02)
    with pytest.raises(AssertionError, match="every fixation"):
        check.compare(svg, fixations.iloc[1:], areas)
    with pytest.raises(AssertionError, match="every area"):
        check.compare(svg, fixations, areas.iloc[1:])
    moved = svg.replace(
        '<g class="xy" transform=""', '<g class="xy" transform="translate(50,50)"'
    )
    with pytest.raises(AssertionError, match="fills the figure"):
        check.compare(moved, fixations, areas)


@pytest.mark.skipif(not chrome_available(), reason="needs Chrome to draw the figure")
def test_made_up_trials_are_drawn_as_made_up_and_a_change_is_noticed(tmp_path):
    from paper import paper_made_up_trials as check

    tables = check.validate(tmp_path, trials=1)
    edges, ends = check.EDGES, check.ENDS
    off = check.largest_difference
    assert off(tables["fixations"], ["x", "y", "diameter"]) < 0.02
    assert off(tables["saccades"], ends) < 0.02
    assert off(tables["fixation_numbers"], ["number", "x"]) < 0.02
    assert tables["fixation_numbers"]["gap_above_circle"].between(0, 10).all()
    assert off(tables["word_boxes"], edges) < 0.02
    heatmap = tables["heatmap"]
    assert off(heatmap, edges) < 0.02
    # Colors are saved as whole RGB values, so one reads back slightly off.
    assert off(heatmap, ["dwell_ms"]) < 0.01 * heatmap["color_bar_top_ms"].iloc[0]

    trial = ("reader1", "trial1")
    words, fixations = check.make_up_trials()
    words = words.set_index(check.TRIAL).loc[[trial]].reset_index()
    fixations = fixations.set_index(check.TRIAL).loc[[trial]].reset_index()
    svg = (tmp_path / "reader1_trial1.svg").read_text(encoding="utf-8")
    drawn = check.read_figure(svg, words["screen_width"].iloc[0])

    moved = check.compare(words, fixations.assign(x=fixations["x"] + 1), drawn)
    assert off(moved["fixations"], ["x"]) == pytest.approx(1, abs=0.02)
    assert off(moved["saccades"], ends) == pytest.approx(1, abs=0.02)
    longer = fixations.assign(duration_ms=fixations["duration_ms"] + 100)
    longer = check.compare(words, longer, drawn)
    assert off(longer["fixations"], ["diameter"]) > 1
    assert off(longer["heatmap"], ["dwell_ms"]) > 90
    wider = check.compare(words.assign(width=words["width"] + 1), fixations, drawn)
    assert off(wider["word_boxes"], edges) == pytest.approx(1, abs=0.02)
    seen = "stroke: rgb(108, 117, 125); stroke-opacity: "
    assert seen + "1;" in svg
    with pytest.raises(ValueError, match="invisible"):
        check.read_figure(svg.replace(seen + "1;", seen + "0;"), 1)
    faded = check.read_figure(
        svg.replace('style="opacity: 0.5;', 'style="opacity: 0.4;'),
        words["screen_width"].iloc[0],
    )
    faded = check.compare(words, fixations, faded)["heatmap"]
    assert off(faded, ["dwell_ms"]) > 0.05 * faded["color_bar_top_ms"].iloc[0]
    with pytest.raises(ValueError, match="Fixations: 29 made up, 30 drawn"):
        check.compare(words, fixations.iloc[1:], drawn)


def test_interaction_benchmark_distinguishes_real_data_work_and_reruns(tmp_path):
    import json
    import subprocess
    import sys

    target = tmp_path / "interactions.json"
    subprocess.run(
        [
            sys.executable,
            str(Path(bench.__file__).with_name("interaction_benchmark.py")),
            "--json",
            str(target),
        ],
        check=True,
        capture_output=True,
    )
    result = json.loads(target.read_bytes())
    first, switch, color, narrowed = result["interactions"]
    assert first["stages"]["read_demo"] > 0 and first["stages"]["normalize"] > 0
    assert first["reading"] != switch["reading"] == color["reading"]
    assert switch["color_by"] != color["color_by"]
    for interaction in (switch, color):
        assert (
            interaction["stages"]["read_demo"]
            == interaction["stages"]["normalize"]
            == 0
        )
        assert (
            interaction["stages"]["build_figure"] > 0
            and interaction["stages"]["select_trial_rows"] > 0
        )
    assert narrowed["reading"] == color["reading"]
    # A rerun names the frames it keys caches on. The demo's raw tables are a
    # few thousand rows; one reading's raw-gaze samples are over 10,000, so a
    # hash that size means a slice lost its name.
    for interaction in (switch, color, narrowed):
        assert interaction["hashed"]["largest_rows"] < 10_000, interaction["hashed"]
    assert [set(s) for s in result["new_sessions"]] == [
        {"first_run_s", "rss_growth_mb"}
    ] * 2


def test_scaled_trial_switch_does_not_rehash_the_input_tables():
    from benchmarks.interaction_benchmark import profile_interactions, scaled_corpus

    dataset = scaled_corpus(2, 1)
    first, switch, color, narrowed = profile_interactions(dataset, sessions=0)[
        "interactions"
    ]
    assert (
        first["reading"] != switch["reading"] == color["reading"] == narrowed["reading"]
    )
    smallest_table = min(len(table) for table in dataset.values())
    for event in (switch, color, narrowed):
        assert event["hashed"]["largest_rows"] < smallest_table, event["hashed"]


def test_corpus_paper_uses_canonical_passage_ids_and_breaks_ties(tmp_path, monkeypatch):
    import pandas as pd

    monkeypatch.setenv("PAPER_FIGURES_DIR", str(tmp_path))
    from paper import paper_fig_corpus as paper

    # The ordinary reports have several equally large reader cohorts. A reader
    # supplies many word rows, and the loader has already composed the text ID.
    words = pd.DataFrame(
        {
            "text_id": ["2_0_1_Adv"] * 2 + ["1_0_1_Adv"] * 3,
            "participant_id": ["q", "r", "s", "t", "s"],
        }
    )
    assert paper._busiest_text(words) == ("1_0_1_Adv", 2)
    assert paper._busiest_text(words.iloc[::-1]) == ("1_0_1_Adv", 2)
