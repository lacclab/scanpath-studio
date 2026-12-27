"""Source headers survive detached frames and the scripts shared from them."""

from __future__ import annotations

import runpy

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.figures import code_snippet
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.view_request import ViewRequest
from scanpath_studio.ui import url_state

_FIX = {
    "participant": "P",
    "trial": "T",
    "x": "FX",
    "y": "FY",
    "duration": "DT",
    "timestamp": "TM",
}
_GAZE = {"participant": "P", "trial": "T", "x": "GX", "y": "GY", "timestamp": "TM"}


def _table():
    return pd.DataFrame(
        {
            "P": ["p"] * 2,
            "T": ["t"] * 2,
            "FX": [10, 20],
            "FY": [20, 30],
            "DT": [50, 70],
            "TM": [45, 110],
        }
    )


def test_source_named_frames_remain_plottable_after_a_merge():
    loaded = api.load_scanpath_data(fixations=_table(), fixation_schema=_FIX)
    fixes = loaded.fixations.merge(
        pd.DataFrame({"P": ["p"], "group": ["early"]}), on="P"
    )
    assert not fixes.attrs
    figure = api.plot_scanpath(None, fixes, "p", "t", column_names=loaded.column_names)
    assert [list(t.x) for t in figure.data if t.name == "Fixations"] == [[10, 20]]
    assert api.animate_scanpath(
        None, fixes, "p", "t", column_names=loaded.column_names
    ).frames
    comparison = api.compare_scanpaths(
        loaded.words, fixes, ("p", "t"), ("p", "t"), column_names=loaded.column_names
    )
    assert [list(t.x) for t in comparison.data if "markers" in str(t.mode)] == [
        [10, 20]
    ] * 2
    assert not fixes.attrs and "x" not in fixes
    with pytest.raises(ValueError, match="Both 'FX' and 'x'"):
        api.plot_scanpath(
            None, fixes.assign(x=9), "p", "t", column_names=loaded.column_names
        )


def test_partial_maps_keep_the_samples_own_headers():
    loaded = api.load_scanpath_data(
        fixations=_table(), fixation_schema=_FIX, names="canonical"
    )
    raw = api.load_raw_gaze(
        _table().rename(columns={"FX": "GX", "FY": "GY"}), raw_gaze_schema=_GAZE
    )
    figure = api.plot_scanpath(
        *loaded,
        "p",
        "t",
        column_names=loaded.column_names,
        raw_gaze=raw,
        show_raw_gaze=True,
        fixation_hover_fields=["FX", "FY"],
    )
    hovers = {t.name: t.hovertemplate for t in figure.data}
    assert "X (FX)" in hovers["Fixations"] and "Y (FY)" in hovers["Fixations"]
    assert "X (GX)" in hovers["Raw gaze"] and "Y (GY)" in hovers["Raw gaze"]


def test_share_gaze_only_replays_the_mapping_after_filling_the_file(
    tmp_path, monkeypatch
):
    gaze = _table().rename(columns={"FX": "GX", "FY": "GY"})
    stored = {"raw_gaze": gaze, "source_recipe": {"schemas": {"raw_gaze": _GAZE}}}
    source = url_state._stored_snippet_source(stored, "Study")
    view = ViewRequest(
        mode=Mode.STATIC,
        settings={**api.figure_options("static"), "show_raw_gaze": True},
        participant="p",
        trial="t",
    )
    code = code_snippet.reproduction_code(source, view)
    assert "raw_gaze_schema=" in code.python and "--raw-gaze-schema" in code.cli
    assert "raw_gaze.csv" in source.note and "words.csv" not in source.note
    gaze.to_csv(tmp_path / "raw_gaze.csv", index=False)
    monkeypatch.chdir(tmp_path)
    saved = []
    monkeypatch.setattr(
        api, "save_figure", lambda fig, *args, **kwargs: saved.append(fig)
    )
    script = tmp_path / "reproduce.py"
    script.write_text(code.python)
    runpy.run_path(str(script))
    assert [list(t.x) for t in saved[0].data if t.name == "Raw gaze"] == [[10, 20]]


def test_share_names_the_applied_derivations_and_unknown_import_steps():
    stored = {
        "fixations": _table(),
        "source_recipe": {"derived": ["part"], "steps": ["rotate_page"]},
        "wizard_choices": {
            "filename_derive": {
                "applied": [
                    {
                        "table": "Fixations",
                        "column": "experiment",
                        "mode": "Split on a delimiter",
                        "delimiter": "-",
                    },
                    {
                        "table": "Fixations",
                        "column": "experiment_1",
                        "mode": "Extract with a regex",
                        "pattern": "(?P<part>.*)",
                        "lower": True,
                    },
                ]
            }
        },
    }
    source = url_state._stored_snippet_source(stored, "Study")
    assert "rotate_page" in source.note
    # The applied lines are written as the loader's derive= rules, so the
    # note asks for nothing to be recreated by hand.
    assert "recreate" not in source.note
    assert source.options["derive"] == [
        {"table": "fixations", "column": "experiment", "split": "-"},
        {
            "table": "fixations",
            "column": "experiment_1",
            "pattern": "(?P<part>.*)",
            "lower": True,
        },
    ]
