"""Shared by `tests/test_wire_golden.py` and `scripts/capture_golden.py`.

The golden fixtures pin what users already hold. Share links, settings files
and the recovery cache written by a released version must keep restoring to
the same state. These helpers build the inputs (from the app's own tables, so
they are valid by construction) and turn a session into comparable JSON.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
import math
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from scanpath_studio.shared import session_keys as sk

GOLDEN = Path(__file__).resolve().parent / "fixtures" / "golden"
#: A reading of the bundled demo, and a second one for comparisons.
TRIAL = ("l37_273", "l37_273_2_2_2_Adv")
OTHER = ("l7_183", "l7_183_2_2_2_Adv")

#: A comparison of four demo readings, C with its own window and C and D
#: with styles of their own: the settings file's ``selection.compared``.
COMPARED_LINK = (
    "source=demo&participant=l37_273&trial_id=l37_273_2_1_1_Ele&screen=Paragraph"
    "&compare=l7_183:l7_183_2_1_1_Ele&cmp_screen=Paragraph"
    "&compare2=l37_273:l37_273_2_1_2_Ele&cmp2_screen=Paragraph"
    "&compare3=l7_183:l7_183_2_1_2_Ele&cmp3_screen=Paragraph"
    "&fixation_index_range_c=14,22&cmp_c_fixation_color=%23aa3300&cmp_d_fixation_opacity=0.5"
    "&cmp_c_label_pattern=Third+%7Btrial_id%7D"
)
#: What opening a link selects, besides the settings `read_link` covers.
SELECTION_KEYS = ("data_source_choice", "single_participant", "single_trial_id")


class FakeSt:
    """The slice of `streamlit` the link helpers use, without a script run."""

    def __init__(self) -> None:
        self.session_state: dict[str, Any] = {}
        self.query_params: dict[str, str] = {}
        self.notes: list[str] = []

    def _note(self, *args, **kwargs) -> None:
        self.notes.append(" ".join(str(arg) for arg in args))

    warning = info = toast = error = _note


@contextlib.contextmanager
def fake_streamlit() -> Iterator[FakeSt]:
    """Point every module the link helpers touch at one `FakeSt`."""
    from scanpath_studio.ui import app, controls, url_state

    fake = FakeSt()
    modules = (app, controls, url_state)
    saved = [module.st for module in modules]
    for module in modules:
        module.st = fake
    try:
        yield fake
    finally:
        for module, original in zip(modules, saved, strict=True):
            module.st = original


def jsonable(value: Any) -> Any:
    """`value` as plain JSON, or `_SKIP` for what a snapshot leaves out."""
    if isinstance(value, (pd.DataFrame, pd.Series)) or callable(value):
        return _SKIP
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return jsonable(
            {
                field.name: getattr(value, field.name)
                for field in dataclasses.fields(value)
            }
        )
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return _jsonable_container(value)


def _jsonable_container(value: Any) -> Any:
    """A mapping, set or sequence as plain JSON; `_SKIP` for anything else."""
    if isinstance(value, Mapping):
        out = {str(k): jsonable(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v is not _SKIP}
    if isinstance(value, (set, frozenset)):
        return sorted((jsonable(v) for v in value), key=repr)
    if isinstance(value, (list, tuple, np.ndarray)):
        return [jsonable(v) for v in value]
    return _SKIP


_SKIP = object()


def snapshot(state: Mapping[str, Any]) -> dict[str, Any]:
    """The JSON-comparable part of a session, keyed and sorted."""
    out = {}
    for key in sorted(state, key=str):
        value = jsonable(state[key])
        if value is not _SKIP:
            out[str(key)] = value
    return json.loads(json.dumps(out, sort_keys=True))


def _current_styles(value: Any) -> Any:
    """``value`` with the keys of each scanpath style in it, however deep, under
    the names they have now (`link_names.RENAMED_STYLE_KEYS`)."""
    from scanpath_studio.shared.link_names import RENAMED_STYLE_KEYS, renamed

    if isinstance(value, list):
        return [_current_styles(item) for item in value]
    if not isinstance(value, dict):
        return value
    out = {key: _current_styles(item) for key, item in value.items()}
    return renamed(out, RENAMED_STYLE_KEYS) if "fix_color" in out else out


def differences(expected: Mapping[str, Any], actual: Mapping[str, Any]) -> list[str]:
    """Each captured key whose restored value differs, or that is now missing.

    Keys the session has and the capture lacks are ignored, so adding a
    setting never fails here; renaming or re-reading one does. A captured key
    renamed on purpose is looked up under its new name once its old one is
    registered in `session_keys.LEGACY_SESSION_KEYS`, or in `link_names` for a
    figure option and a scanpath style's key. The list of linked
    settings that win over the dataset's own setup may grow in the same way."""
    from scanpath_studio.shared.link_names import RENAMED_OPTIONS
    from scanpath_studio.shared.session_keys import (
        LINK_SETUP_STATE_KEY,
        rename_legacy_keys,
    )

    options = {
        f"{part}{old}": f"{part}{new}"
        for old, new in RENAMED_OPTIONS.items()
        for part in ("", "settings.")
    }
    expected = {
        options.get(key, key): _current_styles(value) for key, value in expected.items()
    }
    problems = []
    for key, value in rename_legacy_keys(expected).items():
        if key not in actual:
            problems.append(f"{key}: missing (was {value!r})")
        elif key == LINK_SETUP_STATE_KEY and actual[key]["choice"] == value["choice"]:
            if lost := set(value["keys"]) - set(actual[key]["keys"]):
                problems.append(f"{key}: no longer lists {sorted(lost)}")
        elif actual[key] != value:
            problems.append(f"{key}: {actual[key]!r} (was {value!r})")
    return problems


def _off_default(default: Any, bounds: tuple) -> Any:
    lo, hi = bounds
    if isinstance(lo, int) and isinstance(hi, int) and not isinstance(default, float):
        value = lo + (hi - lo) * 3 // 7
        return value if value != default else min(lo + 1, hi)
    value = round(lo + (hi - lo) * 0.37, 2)
    return value if value != default else round((lo + hi) / 2, 3)


def maximal_link_state() -> dict[str, Any]:
    """The defaults, with every linkable switch flipped and every bounded
    number moved off its default (inside its bounds)."""
    from scanpath_studio.figures.settings_kinds import BOUNDS
    from scanpath_studio.ui import controls

    state = dict(controls._VIZ_WIDGET_DEFAULTS)
    for key in sk.SHARE_TOGGLE_PARAMS.values():
        state[key] = not bool(state.get(key, False))
    for key, bounds in BOUNDS.items():
        if key in state and isinstance(state[key], (int, float)) and len(bounds) == 2:
            state[key] = _off_default(state[key], bounds)
    for key in (
        *sk.SHARE_INT_RANGE_PARAMS.values(),
        *sk.SHARE_FLOAT_RANGE_PARAMS.values(),
    ):
        current = state.get(key)
        if isinstance(current, (list, tuple)) and len(current) == 2:
            lo, hi = current
            if (
                isinstance(lo, (int, float))
                and isinstance(hi, (int, float))
                and hi > lo
            ):
                step = (hi - lo) / 5
                kind = int if all(isinstance(v, int) for v in current) else float
                state[key] = (kind(lo + step), kind(hi - step))
    return state


def palette_link_states() -> dict[str, dict[str, Any]]:
    """One state per named palette, Compare styles included."""
    from scanpath_studio.figures import presets
    from scanpath_studio.figures.figure_style import PALETTES
    from scanpath_studio.ui import controls

    return {
        name: {
            **controls._VIZ_WIDGET_DEFAULTS,
            **presets.palette_state(name, include_compare=True),
            "global_palette": name,
        }
        for name in PALETTES
    }


def write_link(state: Mapping[str, Any], data_choice: str | None = None) -> str:
    """The query string 🔗 Share → Link writes for `state`."""
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui import url_state

    with fake_streamlit() as fake:
        fake.session_state.update(state)
        fake.session_state["_share_selection"] = {
            "participant_id": TRIAL[0],
            "trial_id": TRIAL[1],
        }
        query, _ = url_state.share_link_query(data_choice or DEMO_CHOICE)
    return query


def current_link_defaults() -> dict[str, Any]:
    """Today's defaults, as `link_defaults.json` holds a version: what an
    unchanged session writes and Share leaves out, what a complete link leaves
    out as well, each palette's own, and the trial summary's fields.

    Not in it: what a gated feature owns, and the screen a dataset declares."""
    from urllib.parse import parse_qsl

    from scanpath_studio.figures import presets
    from scanpath_studio.figures.figure_style import PALETTES
    from scanpath_studio.figures.view_links import GATED_URL_PARAMS, settings_params
    from scanpath_studio.figures.view_request import encode_link
    from scanpath_studio.ui import controls
    from scanpath_studio.ui.dataset_setup import SETUP_DEFAULTS
    from scanpath_studio.ui.trial_filters_ui import DEFAULT_SUMMARY_FIELDS

    implied_params = {*sk.SETUP_PARAMS, *sk.COMPARE_STYLE_PARAMS}
    never = {*sk.URL_OPTIONAL_PARAMS, *GATED_URL_PARAMS} - implied_params

    def written(state: Mapping[str, Any]) -> dict[str, str]:
        params = {k: v for k, v in settings_params(state).items() if k not in never}
        wire = dict(parse_qsl(encode_link(params), keep_blank_values=True))
        del wire["v"]
        return wire

    with fake_streamlit():
        settings = {
            name: text
            for name, text in written(controls.fresh_settings()).items()
            if name not in implied_params
        }
        implied = written({**SETUP_DEFAULTS, **controls.compare_style_defaults()})
        palettes = {
            name: {
                param: text
                for param, text in written(
                    presets.palette_state(name, include_compare=True)
                ).items()
                if {**settings, **implied}.get(param) != text
            }
            for name in PALETTES
        }
    return {
        "settings": settings,
        "implied": implied,
        "palettes": {name: own for name, own in palettes.items() if own},
        "summary_fields": list(DEFAULT_SUMMARY_FIELDS),
    }


def open_link_in_app(query: str) -> dict[str, Any]:
    """The dataset, reading and settings the app shows after opening `query`."""
    at = _app(query)
    at.run()  # the rerun the next click would cause
    assert not at.exception, at.exception
    keys = (*SELECTION_KEYS, *settings_keys())
    return snapshot(
        {key: at.session_state[key] for key in keys if key in at.session_state}
    )


def read_link(query: str) -> dict[str, Any]:
    """The settings a fresh session takes from opening `query`."""
    from urllib.parse import parse_qs

    from scanpath_studio.ui import url_state

    with fake_streamlit() as fake:
        fake.query_params = {
            k: v[0] for k, v in parse_qs(query, keep_blank_values=True).items()
        }
        url_state.apply_url_preset()
        return snapshot(fake.session_state)


# ---------------------------------------------------------------------------
# Settings files: the real writer (Share → File) and reader (an upload)
# ---------------------------------------------------------------------------
class _Upload:
    """What `st.file_uploader` holds."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self.name = "scanpath_studio_settings.json"
        self.size = len(data)
        self.file_id = "golden-settings"

    def getvalue(self) -> bytes:
        return self._data


def settings_keys() -> frozenset[str]:
    from scanpath_studio.shared.session_keys import (
        PLOT_CONFIG_OTHER_STATE_KEYS,
        PLOT_CONFIG_STATE_KEYS,
    )

    return frozenset(PLOT_CONFIG_STATE_KEYS) | frozenset(PLOT_CONFIG_OTHER_STATE_KEYS)


def _app(query: str | None = None):
    from urllib.parse import parse_qs

    from streamlit.testing.v1 import AppTest

    from tests.conftest import APP_SCRIPT

    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["ui"] = "full"
    for key, values in parse_qs(query or "", keep_blank_values=True).items():
        at.query_params[key] = values[0]
    at.run()
    assert not at.exception, at.exception
    return at


def write_settings_file(query: str) -> dict:
    """The file 🔗 Share → File writes after opening `query`."""
    from scanpath_studio.ui import tabs
    from scanpath_studio.ui.url_state import SHARE_SECTION_KEY
    from tests.conftest import SUBTAB_KEY, SUBTAB_SHARE

    written: list[dict] = []
    real = tabs._build_studio_config

    def recording(**kwargs):
        config = real(**kwargs)
        written.append(config)
        return config

    tabs._build_studio_config = recording
    try:
        at = _app(query)
        at.session_state[SUBTAB_KEY] = SUBTAB_SHARE
        at.session_state[SHARE_SECTION_KEY] = "Settings file"
        at.run()
        assert not at.exception, at.exception
    finally:
        tabs._build_studio_config = real
    assert written, "Share → File built no settings file"
    return json.loads(json.dumps(written[-1]))


def read_settings_file(config: dict) -> dict[str, Any]:
    """The settings a fresh session takes from uploading `config`."""
    at = _app()
    at.session_state["plot_config_upload"] = _Upload(json.dumps(config).encode())
    at.run()
    assert not at.exception, at.exception
    at.run()  # the rerun the next click would cause
    assert not at.exception, at.exception
    return snapshot(
        {
            key: at.session_state[key]
            for key in settings_keys()
            if key in at.session_state
        }
    )


# ---------------------------------------------------------------------------
# The recovery cache
# ---------------------------------------------------------------------------
def cache_session() -> dict[str, Any]:
    """An uploaded dataset with annotations and a description, plus the
    maximal settings: what a working session leaves for the cache."""
    words = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "word_id": [1, 2, 3],
            "text": ["The", "quick", "fox"],
            "x": [10.0, 60.0, 130.0],
            "y": [20.0, 20.0, 20.0],
            "width": [45.0, 65.0, 40.0],
            "height": [30.0, 30.0, 30.0],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1"] * 4,
            "trial_id": ["t1"] * 4,
            "x": [25.0, 80.0, 30.0, 140.0],
            "y": [32.0, 33.0, 35.0, 31.0],
            "duration_ms": [210, 180, 240, 200],
        }
    )
    raw_gaze = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "timestamp_ms": [0, 2, 4],
            "x": [24.0, 25.0, None],
            "y": [31.0, 32.0, None],
        }
    )
    import scanpath_studio.dataio.annotations as annotations_mod
    import scanpath_studio.dataio.metadata as md
    from scanpath_studio.dataio.dataset_identity import DATASET_IDS_KEY
    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot
    from scanpath_studio.dataio.source_tables import KEPT_UPLOAD_KEY
    from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

    # The names the user's own files gave the columns, as the wizard records
    # them beside the canonical frames.
    schemas = {
        "words": {"participant": "Reader", "trial": "Paragraph", "text": "Word"},
        "fixations": {"participant": "Reader", "trial": "Paragraph", "duration": "Dur"},
        "raw_gaze": None,
    }

    def read(*sources: str, kind: str = "mapped", note: str = "") -> dict:
        return {"sources": list(sources), "kind": kind, "note": note}

    # What normalization read each column from, under those schemas.
    names = {
        "participant_id": read("Reader"),
        "trial_id": read("Paragraph"),
        "unique_trial_id": read("Paragraph"),
        "text_id": read(kind="generated", note="the trial ID"),
    }
    column_names = {
        "words": {
            **names,
            "word_id": read(kind="generated", note="the row order"),
            "text": read("Word"),
            "line_idx": read(kind="generated", note="1, a single line"),
        },
        "fixations": {
            **names,
            "x": read(kind="computed", note="the fixated word's box center"),
            "y": read(kind="computed", note="the fixated word's box center"),
            "duration_ms": read("Dur"),
            "timestamp_ms": read(
                kind="generated", note="the fixation's order in its trial"
            ),
            "fixation_id": read(kind="generated", note="1, 2, … per trial"),
            "word_id": read(kind="computed", note="assigned from the word boxes"),
        },
    }
    setup = SetupSnapshot(
        canvas_width=1280,
        canvas_height=720,
        monitor_width_mm=531.0,
        viewing_distance_mm=650.0,
        base_font_size=22,
        screen_provenance=Provenance.MEASURED,
        geometry_provenance=Provenance.MEASURED,
    )
    session = {
        **maximal_link_state(),
        "_datasets": {
            CACHE_DATASET: {
                "words": words,
                "fixations": fixations,
                "raw_gaze": raw_gaze,
                "filter_fields": ["condition"],
                "composite_trial_columns": [],
                "schemas": schemas,
                "column_names": column_names,
                "dropped_columns": {
                    "words": ["Notes"],
                    "fixations": [],
                    "raw_gaze": [],
                },
                "setup": setup.to_dict(),
                KEPT_UPLOAD_KEY: _kept_copy(),
            }
        },
        "data_source_choice": CACHE_DATASET,
        "_dataset_descriptions": {CACHE_DATASET: "A three-word pilot."},
        # A private dataset's share links find it by this id, and show its alias.
        DATASET_IDS_KEY: {CACHE_DATASET: "0d6c1e7a-5b8f-4c3e-9a21-7f04b1c2d3e4"},
        DATASET_ALIASES_KEY: {CACHE_DATASET: "Pilot (three words)"},
    }
    # As every app run does: the annotations belong to the open dataset.
    annotations_mod.activate_dataset(session, CACHE_DATASET)
    session["trial_annotations"] = {
        ("p1", "t1"): {"star": True, "tags": ["Review"], "note": "regression?"}
    }
    # A metadata table at each grain, each keyed in its own way: by reader, by
    # reader and trial, and by a text id built from two columns.
    md.activate_dataset(session, CACHE_DATASET)
    session[md.Grain.PARTICIPANT.session_key] = md.Grain.PARTICIPANT.build(
        pd.DataFrame({"Reader": ["p1", "p2"], "age": [31, 40], "L1": ["he", "en"]}),
        "Reader",
        source_name="readers.csv",
    )
    session[md.Grain.TRIAL.session_key] = md.Grain.TRIAL.build(
        pd.DataFrame({"Reader": ["p1"], "Paragraph": ["t1"], "condition": ["easy"]}),
        "Paragraph",
        "Reader",
        source_name="readings.csv",
    )
    session[md.Grain.TEXT.session_key] = md.Grain.TEXT.build(
        pd.DataFrame({"item": ["t"], "list": [1], "genre": ["news"]}),
        ["item", "list"],
        source_name="texts.csv",
    )
    return session


CACHE_DATASET = "Golden corpus"


def _kept_copy():
    """The copy of the files the cache dataset was added from, as ➕ Add
    dataset keeps it: the words and fixations as uploaded, with the columns
    they were not mapped from."""
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.dataio.source_tables import (
        DeriveLine,
        KeptFile,
        KeptTable,
        KeptUpload,
        pack_files,
    )

    words = (
        b"Reader,Paragraph,Word,L,T,W,H,Notes\n"
        b"p1,t1,The,10,20,45,30,first\np1,t1,quick,60,20,65,30,\n"
        b"p1,t1,fox,130,20,40,30,last\n"
    )
    fixations = (
        b"Reader,Paragraph,fx,fy,Dur,Dur_alt\n"
        b"p1,t1,25,32,210,200\np1,t1,80,33,180,170\n"
        b"p1,t1,30,35,240,230\np1,t1,140,31,200,190\n"
    )
    return KeptUpload(
        {
            TableKind.WORDS: KeptTable(
                token="0a1b2c3d4e5f60718293a4b5c6d7e8f9",
                columns=("Reader", "Paragraph", "Word", "L", "T", "W", "H", "Notes"),
                multi=True,
                read_kind="words",
                keep=frozenset({"source_file", "TRIAL_INDEX"}),
                files=pack_files([KeptFile("pilot/words.csv", words)]),
            ),
            TableKind.FIXATIONS: KeptTable(
                token="f9e8d7c6b5a4938271605f4e3d2c1b0a",
                columns=("Reader", "Paragraph", "fx", "fy", "Dur", "Dur_alt"),
                multi=True,
                read_kind="fixations",
                derive=(
                    DeriveLine("Extract with a regex", pattern=r"(?P<site>[a-z]+)/"),
                ),
                files=pack_files([KeptFile("pilot/fixations.csv", fixations)]),
            ),
        }
    )


def _describe_copy(kept) -> dict[str, Any]:
    """A restored copy of a dataset's files, as JSON: how each table reads
    its files, and each file's name and digest."""
    from scanpath_studio.dataio.source_tables import table_record

    return {
        "aggregate_char_boxes": kept.aggregate_char_boxes,
        "tables": {
            str(kind): {
                **table_record(table),
                "files": [
                    [file.name, hashlib.sha256(file.data).hexdigest()]
                    for file in table.load()
                ],
            }
            for kind, table in kept.tables.items()
        },
    }


def read_cache(root: Path) -> dict[str, Any]:
    """What a fresh session restores from the cache at `root`: the keys the
    cache saves for the user, each dataset's own fields (its column names,
    recording setup, filter fields), its annotations, its metadata tables, and
    its frames."""
    import scanpath_studio.dataio.annotations as annotations_mod
    import scanpath_studio.dataio.metadata as md
    from scanpath_studio.dataio.persistence import _SESSION_KEYS, restore_state

    restored: dict[str, Any] = {}
    assert restore_state(restored, root), f"nothing restored from {root}"
    datasets = restored.get("_datasets", {})
    frames = {
        f"{name}/{table}": jsonable(
            frame.astype(object).where(frame.notna(), None).to_dict("list")
        )
        for name, entry in datasets.items()
        for table, frame in entry.items()
        if isinstance(frame, pd.DataFrame) and not frame.empty
    }
    fields = {
        f"{name}/{field}": value
        for name, entry in datasets.items()
        for field, value in snapshot(
            {k: v for k, v in entry.items() if not isinstance(v, pd.DataFrame)}
        ).items()
    }
    from scanpath_studio.dataio.source_tables import KEPT_UPLOAD_KEY, kept_upload

    # The copy of the files a dataset was added from, which a snapshot skips.
    fields.update(
        {
            f"{name}/{KEPT_UPLOAD_KEY}": _describe_copy(kept)
            for name, entry in datasets.items()
            if (kept := kept_upload(entry)) is not None
        }
    )
    annotations_mod.activate_dataset(restored, CACHE_DATASET)
    notes = sorted(
        (
            {"participant_id": key[0], "trial_id": key[1], **jsonable(value)}
            for key, value in (restored.get("trial_annotations") or {}).items()
        ),
        key=lambda row: (row["participant_id"], row["trial_id"]),
    )
    md.activate_dataset(restored, CACHE_DATASET)
    metadata = {
        str(grain): {
            "source_name": table.source_name,
            "id_column": table.id_column,
            "id_columns": list(table.id_columns),
            "participant_column": table.participant_column,
            # A field's dtype picks its filter control (a range or a list).
            "fields": [[field.name, field.dtype] for field in table.fields],
            "frame": jsonable(
                table.frame.astype(object)
                .where(table.frame.notna(), None)
                .to_dict("list")
            ),
        }
        for grain in md.Grain
        if (table := restored.get(grain.session_key)) is not None
    }
    state = snapshot({k: v for k, v in restored.items() if k in _SESSION_KEYS})
    return {
        "state": state,
        "datasets": fields,
        "annotations": notes,
        "metadata": metadata,
        "frames": frames,
    }


# ---------------------------------------------------------------------------
# Figures: the API's output, normalized so only our own drawing counts
# ---------------------------------------------------------------------------
def _typed_array(value: Mapping) -> np.ndarray | None:
    """Plotly's `{"dtype", "bdata"[, "shape"]}` encoding of an array, decoded."""
    import base64

    if set(value) - {"dtype", "bdata", "shape"} or not {"dtype", "bdata"} <= set(value):
        return None
    array = np.frombuffer(
        base64.b64decode(value["bdata"]), dtype=np.dtype(value["dtype"])
    )
    shape = value.get("shape")
    if shape:
        dims = (
            [int(d) for d in str(shape).split(",")] if isinstance(shape, str) else shape
        )
        array = array.reshape(dims)
    return array


def _normal(value: Any) -> Any:
    if isinstance(value, Mapping) and (array := _typed_array(value)) is not None:
        value = array
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        return round(value, 6) if math.isfinite(value) else repr(value)
    if isinstance(value, Mapping):
        return {str(k): _normal(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normal(v) for v in value]
    if isinstance(value, (pd.Timestamp, np.datetime64)):
        return str(value)
    return value


def figure_digest(fig) -> str:
    """A hash of the figure as our code built it. Plotly's template is left
    out, and every array (Plotly's typed-array encoding included) is decoded to
    a list of floats rounded to six places, so neither a Plotly upgrade nor a
    last-bit difference in the arithmetic changes it."""
    import hashlib

    data = fig.to_dict()
    data.get("layout", {}).pop("template", None)
    text = json.dumps(_normal(data), sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()


#: The pinned figures: which builder, and the options it is given. The options
#: are stored beside the digest, so adding a figure option changes neither.
#: "Maximal" turns every spatial layer on and moves colour, size and opacity
#: off their defaults.
FIGURE_CASES: dict[str, tuple[str, dict[str, Any]]] = {
    "static-default": ("static", {}),
    "static-maximal": (
        "static",
        {
            "show_word_boxes": True,
            "show_text": True,
            "show_fixations": True,
            "show_fixation_index": True,
            "show_saccades": True,
            "show_saccade_arrows": True,
            "show_heatmap": True,
            "show_raw_gaze": True,
            "heatmap_style": "Smoothed",
            "heatmap_colorscale": "Greens",
            "heatmap_opacity": 0.8,
            "color_by": "duration_ms",
            "fixation_colorscale": "Viridis",
            "fixation_opacity": 0.5,
            "marker_size_range": [5, 20],
            "marker_size_scale": "log",
            "saccade_color": "#123456",
            "saccade_opacity": 0.5,
            "fixation_outline_color": "#336699",
        },
    ),
    "animation-default": ("animation", {}),
    "comparison-default": ("comparison", {}),
}


#: The screen every pinned figure draws: each demo trial has several, and the
#: pinned figures are of its paragraph.
SCREEN = "Paragraph"


def build_figure(kind: str, options: Mapping[str, Any]):
    """One pinned figure, through the public API on the bundled demo."""
    from scanpath_studio import api

    words, fixations = api.load_sample_data()
    if kind == "static":
        raw_gaze = api.load_sample_raw_gaze()
        return api.plot_scanpath(
            words, fixations, *TRIAL, screen=SCREEN, raw_gaze=raw_gaze, **options
        )
    if kind == "animation":
        return api.animate_scanpath(words, fixations, *TRIAL, screen=SCREEN, **options)
    return api.compare_scanpaths(
        words, fixations, TRIAL, OTHER, screen=SCREEN, screen_b=SCREEN, **options
    )


# ---------------------------------------------------------------------------
# The other files a user holds, one capture per format version
# ---------------------------------------------------------------------------
#: One folder per file format and version, ``<format>-v<version>``: the file
#: as the version writing that format wrote it, and what it read as then. A
#: format version is captured once and never rewritten, as a release is.
FORMATS = GOLDEN / "formats"
#: What the CLI writes now: re-captured when a change means to alter it.
OUTPUTS = GOLDEN / "outputs.json"


def format_versions() -> dict[str, int]:
    """Each file format the captures pin, at the version written now."""
    import scanpath_studio.dataio.annotations as annotations_mod
    from scanpath_studio.analysis import analysis_recipe
    from scanpath_studio.figures import presets

    return {
        "settings": sk.PLOT_CONFIG_SCHEMA_VERSION,
        "annotations": annotations_mod.SCHEMA_VERSION,
        "designs": presets.DESIGNS_FILE_SCHEMA,
        "recipe": analysis_recipe.RECIPE_VERSION,
    }


def released_link_defaults() -> int:
    """The last version of the link defaults that a release wrote into links."""
    from urllib.parse import parse_qsl

    from scanpath_studio.figures.link_defaults import link_version

    links = (
        case["query"]
        for path in GOLDEN.glob("v*/links.json")
        for case in json.loads(path.read_text(encoding="utf-8")).values()
    )
    return max((link_version(dict(parse_qsl(q))) or 0 for q in links), default=0)


def format_dir(name: str, version: int) -> Path:
    return FORMATS / f"{name}-v{version}"


def write_annotations_file() -> str:
    """The annotations file 🗂️ Data → Annotations exports: favorites, tags
    and notes on two demo readings, one of them on a screen of its own, and
    flags and tags on that screen's fixations and words."""
    import scanpath_studio.dataio.annotations as annotations_mod
    from scanpath_studio.shared.constants import DEMO_CHOICE

    store = {
        TRIAL: {
            "star": True,
            "tags": ["Review", "skim"],
            "note": "regression?",
        },
        (*TRIAL, SCREEN): {
            "star": False,
            "tags": ["Paragraph"],
            "note": "",
            "fixations": [
                {"fixation_id": "3", "eye": "R", "flagged": True, "tags": []},
                {"fixation_id": "12", "flagged": False, "tags": ["Blink", "drift"]},
            ],
            "words": [{"word_id": "4", "flagged": True, "tags": ["Rare"]}],
        },
        OTHER: {"star": True, "tags": [], "note": "clean reading"},
    }
    return annotations_mod.serialize(store, dataset=DEMO_CHOICE)


def read_annotations_file(text: str) -> list[dict]:
    """What importing ``text`` restores, as the records an export writes."""
    import scanpath_studio.dataio.annotations as annotations_mod

    return annotations_mod.store_to_records(annotations_mod.deserialize(text))


def write_designs_file() -> str:
    """The file My presets → Export writes for two saved designs: the
    maximal settings, and a palette's."""
    from scanpath_studio.figures import presets

    def design(state: Mapping[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in state.items() if presets.is_design_key(k)}

    library = {
        "Maximal": design(maximal_link_state()),
        "Print": design(palette_link_states()["Print / grayscale"]),
    }
    return presets.designs_to_json(json.loads(json.dumps(library)))


def read_designs_file(text: str) -> dict[str, Any]:
    """What My presets → Import restores from ``text``, and its notes."""
    from scanpath_studio.figures import presets

    notes: list[str] = []
    designs = presets.designs_from_json(text, report=notes)
    return {
        "designs": {name: snapshot(values) for name, values in designs.items()},
        "notes": notes,
    }


def read_settings_view(config: dict) -> dict[str, Any]:
    """What `api.figure_from_settings` and ``render --settings`` read from
    ``config``: the reading, the mode and each figure option as its own
    ``settings.<option>`` entry, so an option read from a key the file
    already holds is one more entry, not a changed one."""
    import dataclasses
    import warnings

    from scanpath_studio.figures.saved_view import read_view

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        view = read_view(config)
    fields = {
        field.name: getattr(view, field.name) for field in dataclasses.fields(view)
    }
    options = fields.pop("settings")
    fields |= {f"settings.{key}": value for key, value in options.items()}
    if fields.get("compare") is not None:
        fields["compare"] = _flat_comparison(fields["compare"])
    return snapshot(fields)


#: The per-reading fields a recipe loads a reading with: never read from or
#: written to a settings file, so the captures leave them out of C and D.
_RECIPE_ONLY_FIELDS = frozenset({"files", "found_in_samples"})
#: B's `ReadingFiles` fields as the captures froze them. A field added since
#: is not in any capture, and no settings file fills one (`saved_view` never
#: reads B's files), so a capture has nothing to pin it to.
_CAPTURED_FILE_FIELDS = (
    "words",
    "fixations",
    "raw_gaze",
    "schemas",
    "caveats",
    "samples_only",
)


def _flat_comparison(compare: Any) -> dict[str, Any]:
    """``compare`` in the shape the captures froze it in: B's own fields,
    and the files a recipe loads it from, beside the comparison's options,
    with no dataset spelled ``""``. A capture pins what a settings file
    restores, not how the type nests it."""
    import dataclasses

    def reading(value: Any) -> dict[str, Any]:
        return {
            field.name: getattr(value, field.name)
            for field in dataclasses.fields(value)
            if field.name not in _RECIPE_ONLY_FIELDS
        }

    b = compare.b
    return {
        "participant": b.participant,
        "trial": b.trial,
        "screen": b.screen,
        "dataset": b.dataset or "",
        "canvas": b.canvas,
        "found_in_samples": b.found_in_samples,
        **{name: getattr(b.files, name) for name in _CAPTURED_FILE_FIELDS},
        "extras": [reading(extra) for extra in compare.extras],
        "layout": compare.layout,
        "compare_stimulus": compare.compare_stimulus,
        "labels": compare.labels,
        "primary_raw_gaze": compare.primary_raw_gaze,
        "palette": compare.palette,
    }


def write_recipe() -> str:
    """The recipe Corpus Analysis → Per text downloads beside a filtered
    cohort profile of the demo."""
    import functools

    from scanpath_studio.ui import corpus_tab
    from tests.conftest import editor_key, pin_view

    captured: list[functools.partial] = []
    real = corpus_tab.partial

    def recording(func, *args, **kwargs):
        callback = real(func, *args, **kwargs)
        if func is corpus_tab._recipe_json and args[2].startswith("cohort_profile_"):
            captured.append(callback)
        return callback

    corpus_tab.partial = recording
    try:
        at = _app()
        at.session_state["filter_participants"] = [OTHER[0]]
        at.run()
        pin_view(at, "Corpus Analysis")
        at.session_state["corpus_subtab"] = "Per text"
        at.run()
        at.selectbox(key=editor_key(at, "ptext_view")).select("Cohort profile").run()
        at.selectbox(key=editor_key(at, "ptext_agg")).select("median").run()
        assert not at.exception, at.exception
    finally:
        corpus_tab.partial = real
    assert captured, "Corpus Analysis offered no cohort profile recipe"
    return captured[-1]()


def _cli(argv: list[str]) -> None:
    import contextlib
    import io

    from scanpath_studio import cli

    with contextlib.redirect_stdout(io.StringIO()):
        cli.main(argv)


def replay_recipe(path: Path) -> dict[str, Any]:
    """What ``scanpath-studio recipe … --sample`` writes for the recipe at
    ``path``: its columns and how many rows."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "profile.csv"
        _cli(["recipe", str(path), "--sample", "-o", str(out)])
        table = pd.read_csv(out)
    return {"columns": list(table.columns), "rows": len(table)}


def export_bundle_outputs(annotations: Path) -> dict[str, Any]:
    """What ``scanpath-studio export`` writes for one demo reading, with its
    tables and ``annotations``: every file's path, ``index.csv``'s columns and
    rows, ``columns.json``, and each table's columns."""
    import io
    import tempfile
    import zipfile

    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / "bundle.zip"
        _cli(
            [
                "export",
                "--sample",
                "-o",
                str(bundle),
                "--formats",
                "html",
                "--tables",
                "fixations,word-measures",
                "-p",
                TRIAL[0],
                "-t",
                TRIAL[1],
                "--screens",
                SCREEN,
                "--annotations",
                str(annotations),
            ]
        )
        with zipfile.ZipFile(bundle) as archive:
            members = sorted(archive.namelist())
            files = {name: archive.read(name) for name in members}
    index = pd.read_csv(
        io.BytesIO(files["index.csv"]), dtype=str, keep_default_na=False
    )
    return {
        "members": members,
        "index_columns": list(index.columns),
        "index": index[["path", "artifact", "format", "status"]].to_dict("records"),
        "columns_json": json.loads(files["columns.json"]),
        "table_columns": {
            name: list(pd.read_csv(io.BytesIO(data), nrows=0).columns)
            for name, data in files.items()
            if name.endswith(".csv") and name != "index.csv"
        },
    }
