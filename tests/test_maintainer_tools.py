"""The benchmark and change verifier run on the files and options named by a maintainer."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
from PIL import Image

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
    assert {*fixations["part"], *areas["part"]} == {"Paragraph"}
    columns = ["participant_id", "unique_trial_id"]
    trial = tuple(fixations[columns].iloc[0])
    fixations = fixations.groupby(columns).get_group(trial)
    areas = areas.groupby(columns).get_group(trial)
    svg = check.draw(sps.load_sample_data(), *trial)

    for shape, report, columns in (
        (check.FIXATION, fixations, check.CENTER),
        (check.AREA, areas, check.EDGES),
    ):
        differences = check.compare(svg, shape, report, columns)
        assert differences.shape == (len(report), len(columns)) and len(report) > 0
        assert differences.max() == 0

        shifted = report.assign(**{columns[1]: report[columns[1]] + 3})
        differences = check.compare(svg, shape, shifted, columns)
        assert differences.max(axis=0) == pytest.approx(
            [3 if column == columns[1] else 0 for column in columns]
        )
        with pytest.raises(AssertionError, match="drawn once"):
            check.compare(svg, shape, report.iloc[1:], columns)


@pytest.mark.skipif(not chrome_available(), reason="needs Chrome to draw the figure")
def test_paper_text_is_closest_to_the_image_of_its_own_paragraph(tmp_path, monkeypatch):
    import scanpath_studio as sps
    from paper import paper_text as check

    monkeypatch.setattr(check, "OUTPUT", tmp_path)
    data = sps.load_sample_data()
    words = pd.read_csv(check.SAMPLE_DATA / "ia.csv")
    trials = words[words["part"] == "Paragraph"].drop_duplicates("image_path")
    own, other = (
        check.load_shown_text(*place)
        for place in trials[["image_path", "image_x", "image_y"]]
        .head(2)
        .itertuples(index=False)
    )
    drawn = check.draw_text(
        data, *trials[["participant_id", "unique_trial_id"]].iloc[0]
    )
    assert own.shape == drawn.shape == (check.HEIGHT, check.WIDTH)
    difference, f_measure = check.brightness_difference, check.f_measure
    assert 0 < difference(own, drawn) < difference(other, drawn) / 2
    assert 1 > f_measure(own, drawn) > 2 * f_measure(other, drawn)


def test_paper_text_measures_on_images_with_known_answers():
    from paper import paper_text as check

    def picture(*text_pixels):
        image = Image.new("RGB", (4, 2), "white")
        for pixel in text_pixels:
            image.putpixel(pixel, (0, 0, 0))
        return check.brightness(image)

    text = picture((0, 0), (1, 0))
    assert check.f_measure(text, text) == 1
    assert check.brightness_difference(text, text) == 0
    assert check.f_measure(text, picture()) == 0  # nothing drawn
    # Three pixels drawn, one of the two shown: precision 1/3, recall 1/2.
    drawn = picture((1, 0), (2, 0), (3, 0))
    assert check.f_measure(text, drawn) == pytest.approx(0.4)
    assert check.brightness_difference(text, drawn) == pytest.approx(3 / 8)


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
