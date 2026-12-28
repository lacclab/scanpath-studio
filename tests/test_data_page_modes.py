"""The Data page's panels and the ✏️ Edit dataset screen, as the app draws them.

Each case opens one panel of the current dataset (Overview, Tables, Data
checks) on the bundled demo or the synthetic trial, or the editor on the demo
or on a small stored dataset, and asserts that its own content is drawn. With
``SCANPATH_SNAPSHOT`` set, each case writes its rendered tree
(`tests/element_tree.py`), so a change that only moves code can be checked
against main's. Run both checkouts serially (``-p no:xdist``).
"""

from __future__ import annotations

from typing import NamedTuple

import pytest

from scanpath_studio.shared.constants import DATA_INSPECTION_KEY, EXPERIMENTAL_ENV_VAR
from tests.conftest import APP_SCRIPT, editor_key, open_dataset_editor, pin_data_view
from tests.element_tree import snapshot, write_snapshot

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

#: The tiny two-line trial the app offers as a data source in tests.
SYNTHETIC_SOURCE = "Synthetic test trial"


class Panel(NamedTuple):
    panel: str
    synthetic: bool = False
    #: Data checks are only offered with the experimental flag on.
    experimental: bool = False


PANELS: dict[str, Panel] = {
    "overview": Panel("Overview"),
    "tables": Panel("Tables"),
    "checks": Panel("Data checks", experimental=True),
    "overview_synthetic": Panel("Overview", synthetic=True),
    "tables_synthetic": Panel("Tables", synthetic=True),
    "checks_synthetic": Panel("Data checks", synthetic=True, experimental=True),
}


def _assert_panel_drawn(at: AppTest, case: Panel) -> None:
    """The panel's own content is on the page, and no other panel's is."""
    subheaders = {s.value for s in at.subheader}
    expanders = {e.label for e in at.expander}
    assert ("Fixations" in subheaders) is (case.panel == "Tables")
    assert ("Recording quality checks" in subheaders) is (case.panel == "Data checks")
    assert bool(at.metric) is (case.panel == "Overview")
    assert ("Derived analysis tables" in expanders) is (case.panel == "Tables")


@pytest.mark.parametrize("name", list(PANELS))
def test_each_panel_draws(name, monkeypatch):
    case = PANELS[name]
    if case.experimental:
        monkeypatch.setenv(EXPERIMENTAL_ENV_VAR, "1")
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    if case.synthetic:
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
    at.run()
    assert not at.exception, at.exception
    pin_data_view(at, section="Current dataset")
    at.session_state[DATA_INSPECTION_KEY] = case.panel
    at.run()
    assert not at.exception, at.exception
    _assert_panel_drawn(at, case)
    write_snapshot(f"data-{name}", snapshot(at))


def test_the_builtin_editor_draws():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=600)
    open_dataset_editor(at)
    assert not at.exception, at.exception
    assert [e.value for e in at.error] == []
    assert at.button(key="builtin_mapping_save")
    write_snapshot("editor-builtin", snapshot(at))


def _stored_editor_app() -> None:
    """✏️ Edit dataset over a stored dataset with Words and Fixations."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.data import normalize
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.shared.constants import DATASET_EDITOR_OPEN_KEY
    from scanpath_studio.ui import dataset_editor
    from scanpath_studio.ui.app import _edit_open_dataset

    name = "Probe"
    if "_datasets" not in st.session_state:
        fixation_schema = {
            "participant": "reader",
            "trial": ["item", "block"],
            "x": "fx",
            "y": "fy",
            "duration": "dwell",
        }
        fixations = normalize(
            TableKind.FIXATIONS,
            pd.DataFrame(
                {
                    "reader": ["p1", "p1", "p2"],
                    "item": ["t1", "t1", "t1"],
                    "block": ["b1", "b1", "b1"],
                    "fx": [10, 60, 20],
                    "fy": [10, 10, 12],
                    "dwell": [250, 260, 200],
                    "alternative": [333, 343, 300],
                }
            ),
            fixation_schema,
            keep_columns={"alternative", "block", "item"},
        )
        word_schema = {
            "participant": "reader",
            "trial": ["item", "block"],
            "word_id": "wid",
            "text": "txt",
            "left": "L",
            "right": "R",
            "top": "T",
            "bottom": "B",
        }
        words = normalize(
            TableKind.WORDS,
            pd.DataFrame(
                {
                    "reader": ["p1", "p1", "p2", "p2"],
                    "item": ["t1"] * 4,
                    "block": ["b1"] * 4,
                    "wid": [1, 2, 1, 2],
                    "txt": ["Hi", "there", "Hi", "there"],
                    "L": [0.0, 50.0, 0.0, 50.0],
                    "R": [40.0, 90.0, 40.0, 90.0],
                    "T": [0.0] * 4,
                    "B": [20.0] * 4,
                }
            ),
            word_schema,
            keep_columns={"item", "block"},
        )
        st.session_state["_datasets"] = {
            name: {
                "fixations": fixations.frame,
                "words": words.frame,
                "schemas": {"fixations": fixation_schema, "words": word_schema},
                "column_names": {
                    "fixations": fixations.names.to_payload(),
                    "words": words.names.to_payload(),
                },
                "composite_trial_columns": ["item", "block"],
            }
        }
        st.session_state["data_source_choice"] = name
        _edit_open_dataset(name)
    if st.session_state.get(DATASET_EDITOR_OPEN_KEY):
        dataset_editor._render_remap_editor(name, st.session_state["_datasets"][name])
        dataset_editor.render_dataset_editor_footer(st.container())


#: A widget to change in the stored editor, and the value to give it.
STORED_EDITS: dict[str, tuple[str, str, object] | None] = {
    "stored": None,
    "stored_duration": ("selectbox", "remap_Probe_fixations_duration", "alternative"),
    "stored_trial": ("multiselect", "remap_Probe_fixations_trial", ["item"]),
}


@pytest.mark.parametrize("name", list(STORED_EDITS))
def test_the_stored_editor_draws(name):
    at = AppTest.from_function(_stored_editor_app, default_timeout=180).run()
    assert not at.exception, at.exception
    if edit := STORED_EDITS[name]:
        kind, key, value = edit
        getattr(at, kind)(key=editor_key(at, key)).set_value(value).run()
        assert not at.exception, at.exception
        assert at.session_state["_remap_dirty"]
    write_snapshot(f"editor-{name}", snapshot(at))
