"""The dataset registry: what each dataset is called, what the Data page says
about it, how the Dataset library lists the public corpora, and when the app
may read local folders.

The golden file is a change detector: it freezes what every surface reads
from the registry, so moving or reshaping the registry shows up as a diff of
user-visible names and text. After an intended change to a name, an About
text or a count, regenerate it with
``uv run python tests/test_dataset_registry.py`` and review the diff.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from unittest.mock import patch

import pytest
import streamlit as st

from scanpath_studio.dataio.corpora import LINK_TOKENS
from scanpath_studio.shared.constants import BUILTIN_SHOWN_NAMES
from scanpath_studio.ui import dataset_registry as registry

GOLDEN = Path(__file__).parent / "fixtures" / "dataset_registry.json"

#: Registry entry fields that hold callables (loaders, file checks), which
#: the snapshot names rather than serializes.
_CALLABLE_FIELDS = ("loader", "files_present", "folder", "download_files")


def _jsonable(value: object) -> object:
    return json.loads(json.dumps(value, default=list))


def _snapshot() -> dict[str, object]:
    tokens = sorted(
        {*registry.public_dataset_registry(), *registry._BUILTIN_DATASET_ABOUT}
        | set(BUILTIN_SHOWN_NAMES)
    )
    with patch.object(st, "session_state", {}):
        datasets = {
            token: {
                "picker_name": registry.picker_name_for(token),
                "display_name": registry.dataset_display_name(token),
                "about": _jsonable(registry.dataset_about(token)),
            }
            for token in tokens
        }
    entries = {
        token: {
            key: (
                sorted(field for field in _CALLABLE_FIELDS if field in spec)
                if key == "callables"
                else _jsonable(value)
            )
            for key, value in {
                **{k: v for k, v in spec.items() if k not in _CALLABLE_FIELDS},
                "callables": None,
            }.items()
        }
        for token, spec in registry.public_dataset_registry().items()
    }
    catalogue = [
        _jsonable(dataclasses.asdict(entry)) for entry in registry.public_catalogue()
    ]
    return {
        "datasets": datasets,
        "registry": entries,
        "catalogue": catalogue,
        "link_tokens": dict(LINK_TOKENS),
    }


def test_the_registry_matches_its_golden_snapshot():
    assert _jsonable(_snapshot()) == json.loads(GOLDEN.read_text("utf-8"))


def test_a_dataset_alias_wins_over_the_picker_name():
    token = next(iter(registry.public_dataset_registry()))
    session = {registry.DATASET_ALIASES_KEY: {token: "My corpus"}}
    with patch.object(st, "session_state", session):
        assert registry.dataset_display_name(token) == "My corpus"
        assert registry.picker_name_for(token) != "My corpus"


def test_public_dataset_registry_hands_out_a_copy():
    copy = registry.public_dataset_registry()
    copy["not a corpus"] = {}
    assert "not a corpus" not in registry.public_dataset_registry()


@pytest.mark.parametrize(
    ("raw", "expected"), [("", True), ("1", True), ("0", False), ("no", False)]
)
def test_the_public_datasets_switch_reads_the_environment(monkeypatch, raw, expected):
    monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", raw)
    assert registry.public_datasets_enabled() is expected


if __name__ == "__main__":
    GOLDEN.write_text(
        json.dumps(_jsonable(_snapshot()), indent=1, ensure_ascii=False, sort_keys=True)
        + "\n",
        "utf-8",
    )
