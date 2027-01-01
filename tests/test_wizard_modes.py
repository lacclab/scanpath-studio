"""The ➕ Add-dataset wizard in each state it can be in, the way the app draws it.

Each case boots the app with the wizard open on the 🗂️ Data page, attaches
some tables (`uploads.read_uploaded_frame` stands in for the uploaders, which
AppTest cannot drive), sets the session values a user's choices would, and
runs it: the name, the tables and their mapping, *Extract IDs*,
the kept fields, *Start from*, Recording setup and the footer are drawn by
`wizard.render_data_setup`, or by its MultiplEYE branch, and none may raise.
A few cases draw the collapsed *Data & mapping* panel instead
(``render_data_setup(active=False)``), or go through ✅ Add dataset first.
With ``SCANPATH_SNAPSHOT`` set, each case writes its rendered tree
(`tests/element_tree.py`) and what it left in session state for ✅ Add dataset
(`STATE_KEYS`, tables as a hash of their cells), so a change that only moves
code in the wizard can be checked against main's. Run both checkouts with
``PYTHONHASHSEED=0`` and ``-p no:xdist``, as `tests/element_tree.py` says.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import pytest

from scanpath_studio.ui.mapping_ui import ADD_ATTEMPTED_KEY
from tests.conftest import APP_SCRIPT, pin_data_view
from tests.element_tree import snapshot, write_snapshot

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

pytestmark = pytest.mark.timeout(300)

# --- the tables a case attaches ------------------------------------------------


def _sample() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The bundled sample's first reader, two trials: EyeLink-named reports
    with conditions, linguistic features and reading measures to keep."""
    from scanpath_studio.dataio.data import read_sample_tables

    words, fixations = read_sample_tables()
    reader = fixations["participant_id"].iloc[0]
    trials = sorted(fixations.loc[fixations["participant_id"] == reader, "TRIAL_INDEX"])
    keep = set(trials[:1]) | {max(trials)}

    def subset(frame):
        rows = frame["participant_id"].eq(reader) & frame["TRIAL_INDEX"].isin(keep)
        return frame[rows].reset_index(drop=True)

    words, fixations = subset(words), subset(fixations)
    # The sample names its page images by this checkout's own path; a file
    # name alone reads the same from any checkout.
    for frame in (words, fixations):
        frame["image_path"] = frame["image_path"].map(
            lambda p: Path(p).name if isinstance(p, str) else p
        )
    # The file each row came from, as an upload of several files records it.
    fixations["source_file"] = (
        fixations["participant_id"].astype(str)
        + "_Trial"
        + fixations["TRIAL_INDEX"].astype(str)
        + "_fixations"
    )
    return words, fixations


def _raw_gaze(fixations: pd.DataFrame) -> pd.DataFrame:
    from scanpath_studio.dataio.data import read_sample_raw_gaze

    raw = read_sample_raw_gaze()
    trials = set(fixations["unique_trial_id"])
    return raw[raw["unique_trial_id"].isin(trials)].head(400).reset_index(drop=True)


def _tables() -> dict[str, pd.DataFrame]:
    """Every table a case can attach, by name."""
    words, fixations = _sample()
    # Columns nothing recognizes: no Trial ID, no coordinates, no duration.
    unmappable = pd.DataFrame({"alpha": ["a", "b"], "beta": [1, 2], "gamma": [3, 4]})
    # Two character boxes per word: the merge toggle's case.
    characters = pd.concat(
        [words, words.assign(IA_LEFT=words["IA_LEFT"] + 3)], ignore_index=True
    )
    # Sixty extra columns, all kept: the wide-table warning.
    wide = fixations.assign(**{f"extra_{i:02d}": i for i in range(60)})
    # Words whose trials no fixation shares, and no reader to match on: the
    # join refuses it once the mapping is complete.
    stray = words.drop(columns=["participant_id"]).assign(
        unique_trial_id="zz_" + words["unique_trial_id"],
        unique_paragraph_id="zz_" + words["unique_paragraph_id"],
    )
    return {
        "fix": fixations,
        "words": words,
        "raw": _raw_gaze(fixations),
        "unmappable": unmappable,
        "characters": characters,
        "wide": wide,
        "stray_words": stray,
    }


#: Each upload box's ``state_prefix``.
_BOX = {"fix": "col_map_fix", "words": "col_map_words", "raw": "col_map_raw_gaze"}


# --- the cases ------------------------------------------------------------------

#: Recording setup's answers, as stored and as setup files name them — spelled
#: out rather than imported, so the cases outlive the wizard's private names.
SCREEN_KNOW = "I know the resolution"
SCREEN_DEFAULT = "Use a common default (2560×1440)"
GEOM_KNOW = "I know them"
GEOM_DEFAULT = "Use typical lab values (screen 597 mm wide, viewed from 800 mm)"
GEOM_SKIP = "Skip — I don't need visual-angle units"
TEXT_BOXES = "Scale to the word boxes"
TEXT_FONT = "I know the font size"
TEXT_DEFAULT = "Use a default (16 px)"
FONT_KNOW = "I know the font"
FONT_UNKNOWN = "I don't know (generic monospace)"

SPLIT = {
    "table": "Fixations",
    "mode": "Split on a delimiter",
    "column": "source_file",
    "delimiter": "_",
    "pattern": None,
    "lower": False,
}
REGEX = {
    "table": "Fixations",
    "mode": "Extract with a regex",
    "column": "source_file",
    "delimiter": None,
    # `TRIAL_INDEX` is a column already: the collision warning.
    "pattern": r"(?P<reader>[^_]+)_(?P<TRIAL_INDEX>Trial\d+)_(?P<kind>\w+)",
    "lower": True,
}
WORDS_SPLIT = {**SPLIT, "table": "Words table", "column": "IA_LABEL"}


@dataclass(frozen=True)
class Case:
    #: The tables attached, by box: ``{"fix": "wide"}`` puts `_tables`' wide
    #: frame in the Fixations box.
    uploads: dict[str, str] = field(default_factory=dict)
    #: Session values set before the run.
    state: dict = field(default_factory=dict)
    #: A local install (the folder fields, *Stimulus images*) or a shared server.
    local: bool = True
    #: Past the wizard: the collapsed *Data & mapping* panel.
    collapsed: bool = False
    #: The wizard's MultiplEYE format: ``"folder"``, ``"missing"``, ``"upload"``
    #: or ``"none"`` (the format chosen, nothing read yet).
    multipleye: str | None = None
    #: *Stimulus images* pointed at a folder holding one text's page.
    images: bool = False
    #: What the user does after the first run.
    then: Callable[[AppTest], None] | None = None


def _click(key: str) -> Callable[[AppTest], None]:
    def act(at: AppTest) -> None:
        next(b for b in at.button if b.key == key).click().run()

    return act


def _copy_from_an_added_dataset(at: AppTest) -> None:
    """✅ Add dataset, ➕ Add data again, then *Start from → A dataset you
    added* and *Copy its setup*: the second wizard is filled in from the first."""
    _click("wizard_finalize")(at)
    assert len(at.session_state["_datasets"]) == 1
    _click("add_data_btn")(at)
    at.session_state["wizard_start_from"] = "A dataset you added"
    at.run()
    _click("wizard_copy_setup")(at)


def _copy_then_undo(at: AppTest) -> None:
    _copy_from_an_added_dataset(at)
    _click("wizard_restore_undo")(at)


FIX_WORDS = {"fix": "fix", "words": "words"}
RESTORED = {
    "canvas_width": 1920,
    "canvas_height": 1080,
    "monitor_width_mm": 520.0,
    "viewing_distance_mm": 650.0,
    "base_font_size": 22,
    "line_spacing": 1.5,
    "scale_text_to_boxes": False,
    "font_family": "'Courier New', monospace",
    "provenance": {"screen": "measured", "geometry": "measured", "text": "measured"},
}

CASES: dict[str, Case] = {
    # Nothing attached: the upload nudge, every table's empty box, Add off.
    "empty": Case(),
    "empty_hosted": Case(local=False),
    # A file attached that gave no rows.
    "rowless": Case(state={"col_map_fix_upload": ["empty.csv"]}),
    # ✕ Cancel: the leave prompt.
    "cancel": Case(FIX_WORDS, then=_click("cancel_add_data")),
    "fixations": Case({"fix": "fix"}),
    "words": Case({"words": "words"}),
    "fixations_words": Case(FIX_WORDS),
    "fixations_words_raw_gaze": Case({**FIX_WORDS, "raw": "raw"}),
    # *Stimulus images*, and how many readings its folder has a page for.
    "stimulus_images": Case(FIX_WORDS, images=True),
    "raw_gaze_only": Case({"raw": "raw"}),
    # A raw-gaze table that maps nothing: left out beside the others…
    "raw_gaze_ignored": Case({**FIX_WORDS, "raw": "unmappable"}),
    # …and the blocker when it is the only table.
    "raw_gaze_only_blocked": Case({"raw": "unmappable"}),
    # Required fields unmapped: Add stays clickable, *Still needed* says why…
    "blocked": Case({"fix": "unmappable"}),
    # …and after a click every one is red and listed above it.
    "blocked_attempted": Case({"fix": "unmappable"}, {ADD_ATTEMPTED_KEY: True}),
    # A complete mapping the join refuses: the error above a disabled Add.
    "failed_add": Case({"fix": "fix", "words": "stray_words"}),
    "character_boxes_merged": Case(
        {"fix": "fix", "words": "characters"}, {"wizard_aggregate_char_boxes": True}
    ),
    "wide_keep": Case(
        {"fix": "wide"},
        {"wizard_keep_col_map_fix": [f"extra_{i:02d}" for i in range(60)]},
    ),
    # *Extract IDs*: switched on, nothing applied yet…
    "derive_on": Case(FIX_WORDS, {"wizard_filename_split": True}),
    # …one split applied…
    "derive_split": Case(
        FIX_WORDS,
        {"wizard_filename_split": True, "wizard_filename_applied": [SPLIT]},
    ),
    # …two lines, a lowercased regex whose group names a column already, and a
    # split of the Words table…
    "derive_regex_two_lines": Case(
        FIX_WORDS,
        {
            "wizard_filename_split": True,
            "wizard_filename_line_count": 2,
            "wizard_filename_mode": "Extract with a regex",
            "wizard_filename_regex": REGEX["pattern"],
            "wizard_filename_regex_lower": True,
            "wizard_filename_table_1": "Words table",
            "wizard_filename_column_1": "IA_LABEL",
            "wizard_filename_applied": [REGEX, WORDS_SPLIT],
        },
    ),
    # …Apply pressed, which maps the columns it made as ids…
    "derive_apply_clicked": Case(
        FIX_WORDS,
        {"wizard_filename_split": True},
        then=_click("wizard_filename_apply"),
    ),
    # …a second line added…
    "derive_add_line": Case(
        FIX_WORDS,
        {"wizard_filename_split": True},
        then=_click("wizard_filename_another"),
    ),
    # …and a pattern that does not compile, which keeps Apply off.
    "derive_bad_regex": Case(
        FIX_WORDS,
        {
            "wizard_filename_split": True,
            "wizard_filename_mode": "Extract with a regex",
            "wizard_filename_regex": "(?P<reader",
        },
    ),
    # Recording setup, every line on an assumption.
    "setup_assumed": Case(
        FIX_WORDS,
        {
            "wizard_setup_screen_mode": SCREEN_DEFAULT,
            "wizard_setup_geometry_mode": GEOM_DEFAULT,
            "wizard_setup_text_mode": TEXT_DEFAULT,
            "wizard_setup_font_mode": FONT_UNKNOWN,
        },
    ),
    # Every line known: a point size converted through the monitor's width.
    "setup_known_pt": Case(
        FIX_WORDS,
        {
            "wizard_setup_screen_mode": SCREEN_KNOW,
            "wizard_setup_screen_w": 1920,
            "wizard_setup_screen_h": 1080,
            "wizard_setup_geometry_mode": GEOM_KNOW,
            "wizard_setup_monitor_mm": 520.0,
            "wizard_setup_text_mode": TEXT_FONT,
            "wizard_setup_font_unit": "pt",
            "wizard_setup_font_pt": 14.0,
            "wizard_setup_font_mode": FONT_KNOW,
            "wizard_setup_font_name": "Courier New",
        },
    ),
    # A pixel size, no physical size, a font typed in.
    "setup_known_px_other_font": Case(
        {"fix": "fix"},
        {
            "wizard_setup_geometry_mode": GEOM_SKIP,
            "wizard_setup_text_mode": TEXT_FONT,
            "wizard_setup_font_unit": "px",
            "wizard_setup_font_px": 20,
            "wizard_setup_font_mode": FONT_KNOW,
            "wizard_setup_font_name": "Other font…",
            "wizard_setup_font_other": "Source Code Pro",
        },
    ),
    # Fit to the word boxes, asked of a dataset with no Words table.
    "setup_boxes_without_words": Case(
        {"fix": "fix"}, {"wizard_setup_text_mode": TEXT_BOXES}
    ),
    # A restored setup pre-answers every line it recorded…
    "restored_setup": Case(
        FIX_WORDS,
        {
            "_wizard_restored_setup": RESTORED,
            "_wizard_restored_meta": {"data_source": "lab.json", "kind": "file"},
        },
    ),
    # …and not a screen it gave no size for, nor a measured monitor of 0 mm.
    "restored_setup_partial": Case(
        FIX_WORDS,
        {
            "_wizard_restored_setup": {
                **{k: v for k, v in RESTORED.items() if not k.startswith("canvas")},
                "monitor_width_mm": 0,
                "scale_text_to_boxes": True,
                "font_family": "'Source Code Pro', monospace",
            },
        },
    ),
    "start_from_file": Case(FIX_WORDS, {"wizard_start_from": "A setup file"}),
    # A dataset added with a column derived, then copied into the next one…
    "start_from_dataset": Case(
        FIX_WORDS,
        {
            "wizard_dataset_name": "Pilot",
            "wizard_dataset_description": "Two trials of one reader.",
            "wizard_filename_split": True,
            "wizard_filename_applied": [SPLIT],
        },
        then=_copy_from_an_added_dataset,
    ),
    # …and Undo, which puts the empty form back.
    "start_from_dataset_undone": Case(
        FIX_WORDS, {"wizard_dataset_name": "Pilot"}, then=_copy_then_undo
    ),
    # Past the wizard: the 🗂️ Data page's collapsed *Data & mapping* panel…
    "collapsed": Case(FIX_WORDS, collapsed=True),
    # …with a mapping still incomplete.
    "collapsed_blocked": Case({"words": "unmappable"}, collapsed=True),
    # The MultiplEYE format: a session set's folder…
    "multipleye_folder": Case(multipleye="folder"),
    "multipleye_folder_missing": Case(multipleye="missing"),
    "multipleye_no_folder_yet": Case(multipleye="none"),
    # …its files, uploaded…
    "multipleye_uploads": Case(multipleye="upload"),
    # …on a shared server, where there is no folder to read…
    "multipleye_hosted": Case(multipleye="none", local=False),
    # …and collapsed.
    "multipleye_collapsed": Case(multipleye="folder", collapsed=True),
}


# --- running a case ---------------------------------------------------------------


def _fake_uploads(monkeypatch, frames: dict[str, pd.DataFrame]) -> None:
    from scanpath_studio.ui import uploads

    monkeypatch.setattr(
        uploads,
        "read_uploaded_frame",
        lambda **kw: frames.get(kw["state_prefix"], pd.DataFrame()),
    )


def _multipleye(monkeypatch, at: AppTest, how: str, root) -> None:
    from tests.multipleye_fixtures import mpe_upload_frames
    from tests.test_multipleye_enrichment import build_multipleye_tree

    at.session_state["wizard_dataset_format"] = "MultiplEYE"
    if how == "upload":
        scan, aoi = mpe_upload_frames()
        _fake_uploads(monkeypatch, {"mpe_fix": scan, "mpe_aoi": aoi})
        at.session_state["wizard_multipleye_from"] = "upload"
        return
    _fake_uploads(monkeypatch, {})
    if how == "folder":
        at.session_state["wizard_multipleye_dir"] = str(build_multipleye_tree(root))
    elif how == "missing":
        at.session_state["wizard_multipleye_dir"] = str(root / "nowhere")


def _wizard(name: str, monkeypatch, tmp_path) -> AppTest:
    from scanpath_studio.ui import app

    case = CASES[name]
    monkeypatch.setenv("SCANPATH_LOCAL_FS", "1" if case.local else "0")
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
    at.session_state["_show_upload_wizard"] = not case.collapsed
    at.session_state["setup_complete"] = case.collapsed
    if case.multipleye is not None:
        _multipleye(monkeypatch, at, case.multipleye, tmp_path / "MultiplEYE_Demo")
    else:
        tables = _tables()
        _fake_uploads(
            monkeypatch,
            {_BOX[box]: tables[table] for box, table in case.uploads.items()},
        )
    if case.images:
        from PIL import Image

        folder = tmp_path / "images"
        folder.mkdir()
        Image.new("RGB", (4, 4), "white").save(folder / "2_2_1_Adv.png")
        at.session_state["wizard_stimulus_folder"] = str(folder)
    for key, value in case.state.items():
        at.session_state[key] = value
    pin_data_view(at)
    at.run()
    assert not at.exception, at.exception
    if case.then is not None:
        case.then(at)
        assert not at.exception, at.exception
    return at


#: What a case leaves behind for ✅ Add dataset and the views after it: the
#: assembled dataset, its blockers, its setup, and the store once one is added.
STATE_KEYS = (
    "_wizard_finalize_payload",
    "_wizard_problems_last",
    "_wizard_setup_snapshot",
    "_composite_trial_columns",
    "wizard_filter_fields",
    "_wizard_restored_meta",
    "_datasets",
)


def _plain(value, clean: Callable[[str], str]):
    """``value`` as JSON: a table as its shape, columns and a hash of its
    cells, so two checkouts' tables compare without printing them."""
    if isinstance(value, pd.DataFrame):
        cells = clean(value.to_csv(index=False))
        return {
            "shape": list(value.shape),
            "columns": [str(c) for c in value.columns],
            "cells": hashlib.sha256(cells.encode()).hexdigest()[:16],
        }
    if isinstance(value, dict):
        return {str(k): _plain(v, clean) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        items = [_plain(v, clean) for v in value]
        # A set's order is the process's, not the code's.
        return items if isinstance(value, list | tuple) else sorted(map(repr, items))
    if hasattr(value, "item"):  # a NumPy scalar
        value = value.item()
    plain = value is None or isinstance(value, str | int | float | bool)
    return value if plain else repr(value)


def _state(at: AppTest, clean: Callable[[str], str]) -> str:
    present = {k: at.session_state[k] for k in STATE_KEYS if k in at.session_state}
    return json.dumps(_plain(present, clean), indent=1, sort_keys=True) + "\n"


@pytest.mark.parametrize("name", list(CASES))
def test_the_wizard_draws_in_every_state(name, monkeypatch, tmp_path):
    at = _wizard(name, monkeypatch, tmp_path)

    # This test's own folders (the session set's, the saved work's) are named
    # the same on every run.
    def clean(text: str) -> str:
        text = text.replace(str(tmp_path), "<tmp>")
        return re.sub(r"pytest-\d+", "pytest-N", text)

    write_snapshot(f"wizard_{name}", clean(snapshot(at) + _state(at, clean)))


def test_add_warns_when_an_optional_gaze_table_would_be_left_out(monkeypatch, tmp_path):
    at = _wizard("raw_gaze_ignored", monkeypatch, tmp_path)
    assert any(
        "To include raw gaze, fix its column mapping" in w.value for w in at.warning
    )
    assert not at.button(key="wizard_finalize").disabled


def test_word_order_is_a_choice_in_the_words_row(monkeypatch, tmp_path):
    from tests.conftest import editor_key

    at = _wizard("fixations_words", monkeypatch, tmp_path)
    key = "col_map_words_word_order"
    picker = at.selectbox(key=editor_key(at, key))
    assert picker.value is None
    assert "Row order" in picker.options
    picker.set_value("@rows").run()
    assert not at.exception
    assert at.selectbox(key=editor_key(at, key)).value == "@rows"
