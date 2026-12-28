"""`current_dataset_name`: the name ``{dataset_name}`` renders to in captions,
export file names and the Compare picker."""

from __future__ import annotations

from unittest.mock import patch

import streamlit as st

from scanpath_studio.shared.constants import DEMO_CHOICE, SYNTHETIC_CHOICE
from scanpath_studio.ui import dataset_registry
from scanpath_studio.ui.data_source import current_dataset_name


def test_it_is_the_name_the_dataset_picker_shows():
    for token in (DEMO_CHOICE, SYNTHETIC_CHOICE):
        with patch.object(st, "session_state", {"data_source_choice": token}):
            assert current_dataset_name() == dataset_registry.dataset_display_name(
                token
            )


def test_it_is_empty_with_no_dataset_chosen():
    with patch.object(st, "session_state", {}):
        assert current_dataset_name() == ""


def test_it_is_empty_without_a_session():
    """A headless render's ``{dataset_name}`` is empty, as an unnamed CLI
    render's is, rather than a placeholder the app would not show."""
    assert current_dataset_name() == ""
