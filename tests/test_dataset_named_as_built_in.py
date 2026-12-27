"""A dataset of the user's saved under the name a built-in dataset shows: it opens
as its own tables, keeps its name through an edit, and owns the settings files
that name it so.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from scanpath_studio import api, cli
from scanpath_studio.dataio import persistence
from scanpath_studio.shared.constants import DEMO_CHOICE, SAMPLE_DATA_NAME


def test_a_saved_dataset_of_that_name_is_the_files_own(tmp_path, monkeypatch):
    """A dataset saved under the name the sample data shows owns a file
    that names it so; the built-in's own token still opens the built-in."""
    monkeypatch.setattr(
        persistence,
        "stored_dataset_names",
        lambda: frozenset({SAMPLE_DATA_NAME.upper()}),
    )
    with pytest.raises(SystemExit, match="Provide exactly one input"):
        _render_saved(tmp_path, SAMPLE_DATA_NAME)
    assert _render_saved(tmp_path, DEMO_CHOICE).stat().st_size > 0


def _render_saved(tmp_path, recorded: str):
    settings = tmp_path / "saved.json"
    settings.write_text(
        json.dumps(
            {
                "schema": 11,
                "mode": "static",
                "data_source": recorded,
                "selection": {
                    "participant_id": "l7_183",
                    "trial_id": "l7_183_2_2_5_Ele",
                    "screen_id": "Paragraph",
                },
                "settings": {},
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "saved.html"
    cli.main(["render", "--settings", str(settings), "-o", str(out)])
    return out


def test_a_dataset_of_yours_by_that_name_stays_yours():
    """A dataset saved under the name the sample data shows opens as its own
    tables, listed as yours beside the built-in."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.dataio.synthetic import load_synthetic_data
    from tests.conftest import APP_SCRIPT

    words, fixations = api.load_scanpath_data(*load_synthetic_data(), names="canonical")
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state["_datasets"] = {
        SAMPLE_DATA_NAME: {
            "words": words,
            "fixations": fixations,
            "raw_gaze": pd.DataFrame(),
            "filter_fields": [],
            "composite_trial_columns": [],
        }
    }
    at.session_state["data_source_choice"] = SAMPLE_DATA_NAME
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["data_source_choice"] == SAMPLE_DATA_NAME
    options = at.selectbox(key="data_source_picker").options
    assert f"🧪 {SAMPLE_DATA_NAME}" in options
    assert any(option.endswith(f"{SAMPLE_DATA_NAME} (yours)") for option in options)
    # The picked reading is the saved dataset's, not the sample data's.
    (trial,) = set(fixations["trial_id"])
    assert at.session_state["single_trial_id"].endswith(trial)


def test_an_edit_saved_on_a_dataset_of_yours_by_that_name_keeps_it():
    """✏️ Edit dataset's **Name** starts at the name the dataset has, and
    ✅ Save changes keeps it: the edit is saved, the dataset is not renamed
    away from the name links and files know it by."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui import app
    from tests.conftest import (
        APP_SCRIPT,
        editor_key,
        open_dataset_editor,
        pin_data_view,
    )
    from tests.test_remap import TestEditingADatasetThatKeptItsUpload as Kept

    raw_words, raw_fixations = Kept._raw()
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state["_datasets"] = {
        SAMPLE_DATA_NAME: Kept()._entry(words=raw_words, fixations=raw_fixations)
    }
    at.session_state["data_source_choice"] = SAMPLE_DATA_NAME
    at.run()
    open_dataset_editor(at, timeout=180)
    assert not at.exception, at.exception
    name = at.text_input(key=editor_key(at, app.EDITOR_NAME_FIELD_KEY))
    assert name.value == SAMPLE_DATA_NAME
    at.selectbox(
        key=editor_key(at, f"remap_{SAMPLE_DATA_NAME}_fixations_duration")
    ).set_value("dur_alt")
    pin_data_view(at)
    at.run()
    at.button(key=f"remap_apply_{SAMPLE_DATA_NAME}").click()
    pin_data_view(at)
    at.run()
    assert not at.exception, at.exception
    saved = at.session_state["_datasets"][SAMPLE_DATA_NAME]
    assert sorted(saved["fixations"]["duration_ms"]) == [190, 200, 220, 250]
    aliases = (
        at.session_state[app.DATASET_ALIASES_KEY]
        if app.DATASET_ALIASES_KEY in at.session_state
        else None
    )
    assert not (aliases or {}).get(SAMPLE_DATA_NAME)
    assert any(
        s.value.startswith(f"**{SAMPLE_DATA_NAME}** updated") for s in at.success
    )
