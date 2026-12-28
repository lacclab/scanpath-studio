"""Former names of options, flags, links and columns keep reading as the
current ones, and Python says which name replaced one it no longer takes."""

from __future__ import annotations

import argparse
import json

import pandas as pd
import pytest

from scanpath_studio import api, cli
from scanpath_studio.dataio import persistence
from scanpath_studio.figures import code_snippet
from scanpath_studio.figures.figure_fields import parse_style
from scanpath_studio.figures.settings_document import MIGRATIONS, rename_options
from scanpath_studio.figures.view_request import link_params
from scanpath_studio.shared import link_names as names
from scanpath_studio.shared.session_keys import rename_legacy_keys


def _flags(parser: argparse.ArgumentParser) -> set[str]:
    return set(parser._option_string_actions)


def test_every_former_flag_is_one_the_cli_takes():
    known = _flags(cli._render_parser()) | _flags(cli._corpus_parser())
    for old, new in cli._RENAMED_FLAGS.items():
        assert old not in known, old
        # A valued option's name has no `--no-` form.
        assert new in known or old.startswith("--no-"), (old, new)


def test_former_flags_and_style_keys_set_the_current_options():
    parse = cli._render_parser().parse_args
    old = parse(
        ["--no-show-words", "--order-font-size=9", "--fix-index-range", "1:4"]
        + ["--saccade-classes", "forward", "--compare-fix-schema-c", "{}"]
    )
    new = parse(
        ["--no-show-word-boxes", "--fixation-index-font-size=9"]
        + ["--fixation-index-range", "1:4", "--saccade-types", "forward"]
        + ["--compare-fixation-schema-c", "{}"]
    )
    assert vars(old) == vars(new)
    assert old.show_word_boxes is False
    former = cli._parse_style_spec(["fix_color=#112233,opacity=0.5,hollow=on"], "-")
    assert former == {
        "fixation_color": "#112233",
        "fixation_opacity": 0.5,
        "hollow_fixations": True,
    }


@pytest.mark.parametrize("version", [{"v": "2"}, {"v": "2", "defaults": "1"}])
def test_a_link_with_former_names_opens_as_one_with_the_current(version):
    former = {name: str(i) for i, name in enumerate(names.RENAMED_PARAMS)}
    current = {names.RENAMED_PARAMS[name]: text for name, text in former.items()}
    assert link_params(former | version) == link_params(current | version)


def test_a_settings_file_with_former_names_reads_as_the_current():
    former = {
        "settings": {"show_words": False, "word_hover_fields": ["text", "skip_flag"]},
        "compare": [{"fix_color": "#112233", "box_fill_opacity": 0.2}],
    }
    current = {
        "settings": {
            "show_word_boxes": False,
            "word_hover_fields": ["text", "first_pass_skip_flag"],
        },
        "compare": [{"fixation_color": "#112233", "word_box_fill_opacity": 0.2}],
    }
    before = json.dumps(former)
    assert rename_options(former) == current
    assert json.dumps(former) == before
    assert MIGRATIONS[10]({"coloring": {"heatmap_range": [1, 2]}}) == {
        "settings": {"heatmap_color_range": [1, 2]}
    }


def test_a_stored_words_table_gets_the_current_column_names():
    words = pd.DataFrame(
        {
            "skip_flag": [True],
            "skip_flag_source": ["computed"],
            "number_of_regressions_in": [1],
            "regression_in_count": [2],
        }
    )
    payload = {
        "words": words,
        "column_names": {"words": {"skip_flag": {"sources": ["IA_SKIP"]}}},
    }
    persistence._name_words_currently(payload)
    assert payload["words"].to_dict("list") == {
        "first_pass_skip_flag": [True],
        "first_pass_skip_flag_source": ["computed"],
        "number_of_regressions_in": [1],
        "regression_in_count": [2],
    }
    assert list(payload["column_names"]["words"]) == ["first_pass_skip_flag"]


def test_a_setting_that_names_a_former_column_reads_as_the_current():
    assert rename_legacy_keys(
        {
            "global_highlight_column": "skip_flag",
            "global_word_hover_fields": ["text", "first_fixation_ms"],
            "global_show_words": False,
        }
    ) == {
        "global_highlight_column": "first_pass_skip_flag",
        "global_word_hover_fields": ["text", "first_fixation_duration_ms"],
        "global_show_word_boxes": False,
    }
    link = {
        "highlight_column": "skip_flag",
        "word_hover_fields_json": '["text", "skip_flag"]',
    }
    assert link_params(link) == {
        "highlight_column": "first_pass_skip_flag",
        "word_hover_fields_json": '["text", "first_pass_skip_flag"]',
    }
    args = cli._render_parser().parse_args(["--highlight-column", "skip_flag"])
    assert cli._figure_overrides(args)["highlight_column"] == "first_pass_skip_flag"


def test_a_recipe_source_names_its_loader_options_currently():
    with pytest.raises(ValueError, match="'fix_schema' is now 'fixation_schema'"):
        code_snippet.SnippetSource(options={"fix_schema": {}})
    (note,) = code_snippet.upload_caveats({"steps": ["trial_parts_manifest"]})
    assert "trial_screens_manifest" in note


@pytest.mark.parametrize("column", names.RENAMED_COLUMNS)
def test_an_exported_table_with_a_former_column_is_detected(column):
    from scanpath_studio.dataio.data import propose_word_schema

    frame = pd.DataFrame({"participant_id": ["p"], "trial_id": ["t"], column: [1]})
    assert column in propose_word_schema(frame).values()


def test_python_names_what_replaced_a_former_option():
    words, fixations = api.load_sample_data()
    reading = api.list_trials(words, fixations).iloc[0]
    with pytest.raises(TypeError, match="'show_words' .it is now 'show_word_boxes'"):
        api.plot_scanpath(
            words,
            fixations,
            reading["participant_id"],
            reading["unique_trial_id"],
            show_words=False,
        )
    with pytest.raises(ValueError, match="style_b: 'hollow' is now 'hollow_fixations'"):
        parse_style("style_b", {"hollow": True})
