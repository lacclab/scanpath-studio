"""Property tests: invariants checked against thousands of generated inputs.

Each test states something that must hold for *every* input — a value read
back the way it was written, a step that changes nothing the second time, a
point that falls in exactly one box — and lets Hypothesis hunt for the input
that breaks it. The examples a hand-written test picks share the author's
blind spots; these do not.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import functools
import io
import itertools
import json
import math
import shlex
import typing
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qsl

import numpy as np
import pandas as pd
import pytest
from hypothesis import HealthCheck, assume, example, given, settings
from hypothesis import strategies as st

from scanpath_studio import api, cli
from scanpath_studio.analysis import aggregation, analysis_recipe, measures
from scanpath_studio.dataio import annotations as annotations_file
from scanpath_studio.dataio import cohort_audit, data, eyelink, persistence, selection
from scanpath_studio.dataio import metadata as md
from scanpath_studio.dataio.column_names import (
    COMPOSITE,
    CONVERTED,
    MAPPED,
    ColumnNames,
    encode_field_list,
)
from scanpath_studio.dataio.corpora import RESERVED_SOURCE_NAMES
from scanpath_studio.dataio.data_fields import (
    BOX_ROW,
    BROUGHT_MEASURES,
    FIELD,
    FIELDS,
    TOTAL_SKIP,
    Place,
    TableKind,
)
from scanpath_studio.dataio.rda import read_rda
from scanpath_studio.dataio.readings import extract_trial
from scanpath_studio.dataio.trial_filters import (
    Filter,
    Membership,
    Participants,
    Range,
    Readings,
    TrialFilters,
)
from scanpath_studio.figures import (
    authored_trials,
    authoring,
    bundle_snippet,
    code_snippet,
    corpus_style,
    export,
    figure_fields,
    figure_style,
    plots,
    presets,
    settings_document,
    settings_kinds,
    view_links,
)
from scanpath_studio.figures.compared_readings import ComparedReading, ReadingFiles
from scanpath_studio.figures.export import sized_layout
from scanpath_studio.figures.export_formats import FORMAT_FIELDS, TABLE_FIELDS
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.figure_style import (
    LEGEND_ARRANGEMENTS,
    LEGEND_POSITIONS,
    PLAYBACK_SPEED_OPTIONS,
)
from scanpath_studio.shared import documents
from scanpath_studio.shared.constants import (
    SWITCH_OFF,
    SWITCH_ON,
    WORD_KEY,
)
from scanpath_studio.ui import (
    context_menu,
    controls,
    dataset_table,
    dialogs,
    mapping_ui,
    rail_form,
    trial_filters_ui,
    url_state,
)
from tests import rda_fixtures

# Ids as they arrive from a user's file: any text, with the two characters the
# composite-id escaping cares about made common rather than rare.
_ID_TEXT = st.text(
    alphabet=st.one_of(st.sampled_from("_\\:,"), st.characters()),
    max_size=12,
)


# --- Round-trips -----------------------------------------------------------


@given(
    st.sampled_from(["RGB", "opaque RGBA", "RGBA"]),
    st.binary(min_size=4, max_size=128),
    st.text(alphabet="aב猫 ·é", min_size=1, max_size=20),
)
def test_smaller_pngs_preserve_every_channel_and_embedded_metadata(mode, pixels, text):
    from PIL import Image, PngImagePlugin

    from scanpath_studio.figures.export_png import compact_png

    channels = 3 if mode == "RGB" else 4
    values = np.resize(np.frombuffer(pixels, dtype=np.uint8), (24, 48, channels))
    if mode == "opaque RGBA":
        values[:, :, 3] = 255
    metadata = PngImagePlugin.PngInfo()
    metadata.add_itxt("Comment", text)
    with io.BytesIO() as original:
        Image.fromarray(values).save(
            original, "PNG", compress_level=0, pnginfo=metadata, dpi=(300, 300)
        )
        compact = compact_png(original.getvalue())
        assert len(compact) < original.tell()
        with Image.open(original) as before, Image.open(io.BytesIO(compact)) as after:
            assert before.size == after.size
            assert before.info == after.info
            assert before.convert("RGBA").tobytes() == after.convert("RGBA").tobytes()


@given(
    st.lists(st.binary(max_size=160), min_size=1, max_size=7),
    st.integers(min_value=4, max_value=96),
)
def test_disk_bundle_reads_members_across_part_boundaries(members, part_size):
    from scanpath_studio.figures import export_archive

    def write(*, sink):
        for i, value in enumerate(members):
            sink.writestr(str(i), value)
        return None, None

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(export_archive, "_PART_BYTES", part_size)
        patch.setattr(export_archive, "_SMALL_ZIP", 0)
        bundle, _ = export_archive.build_download(write)
        try:
            assert all(
                bundle.part(i).stat().st_size == part_size
                for i in range(bundle.parts - 1)
            )
            with bundle.open() as stream, zipfile.ZipFile(stream) as archive:
                for i in reversed(range(len(members))):
                    assert archive.read(str(i)) == members[i]
        finally:
            bundle.close()


@given(st.lists(st.text(max_size=30), max_size=8))
def test_shared_field_lists_preserve_exact_names_and_order(fields):
    value, as_json = encode_field_list(fields)
    for param in settings_kinds._FIELD_LIST_PARAMS:
        key = param + ("_json" if as_json else "")
        assert settings_kinds.read_link_value(key, value)[1] == fields


@given(st.lists(st.text(max_size=30).map(str.strip).filter(bool), max_size=8))
def test_picked_names_read_back_as_a_link_writes_them(names):
    names = list(dict.fromkeys(names))
    assert selection.read_names(selection.write_names(names)) == names


@given(tags=st.lists(st.text(max_size=12), min_size=1, max_size=4))
def test_the_tags_of_a_written_fixation_rule_read_back(tags):
    """The *Tagged* rule in the code Share writes names the same tags on the
    command line, whatever is typed in one."""
    from scanpath_studio.cli import _parse_fixation_flags
    from scanpath_studio.dataio.item_annotations import clean_tags
    from scanpath_studio.figures.code_snippet import _fixation_flags

    tags = clean_tags(tags)
    assume(tags)
    _, spec = _fixation_flags({"tagged": {"mode": "Highlight", "tags": tags}})
    assert _parse_fixation_flags([spec])["tagged"]["tags"] == tags


# The spellings a setting's own menu offers, and text that looks like each
# kind a link carries: a switch, a number, a pair, a colour, a class list.
_SETTING_OPTIONS = sorted(
    {
        str(option)
        for setting in settings_kinds.SETTINGS.values()
        if isinstance(setting, settings_kinds.Choice)
        for option in setting.options
    }
)
_LINK_TEXT = st.one_of(
    st.text(max_size=20),
    st.sampled_from(_SETTING_OPTIONS),
    st.sampled_from(_SETTING_OPTIONS).map(lambda text: f" {text.upper()} "),
    st.sampled_from(["1", "off", "#12abEF", "regression,forward", "Jet", "1.5"]),
    st.integers(-(10**5), 10**5).map(str),
    st.floats(allow_nan=False, allow_infinity=False).map(repr),
    st.tuples(st.integers(-50, 5000), st.integers(-50, 5000)).map(
        lambda pair: f"{pair[0]},{pair[1]}"
    ),
    st.tuples(st.floats(-50, 5000), st.floats(-50, 5000)).map(
        lambda pair: f"{pair[0]},{pair[1]}"
    ),
)
#: The colour ranges, which have no bounds: their ends stay fractional
#: whichever way they arrive.
_FREE_RANGES = frozenset(
    key
    for key, setting in settings_kinds.SETTINGS.items()
    if setting == settings_kinds.Range()
)


@given(st.sampled_from(sorted(settings_kinds.LINK_PARAMS)), _LINK_TEXT)
def test_a_link_value_is_one_a_stored_setting_keeps(param, raw):
    """What a link seeds for a param is exactly what a settings file, a
    design or the recovery cache would seed for its session key: the two
    readers agree on every value either accepts from a link."""
    try:
        key, _value, clamped = settings_kinds.read_link_value(param, raw)
    except (ValueError, TypeError, OverflowError):
        return
    assert settings_kinds.sanitize_session_value(key, clamped) == clamped


_STORED_SCALAR = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-(10**6), 10**6),
    st.floats(allow_nan=False),
    st.text(max_size=12),
    st.sampled_from(_SETTING_OPTIONS),
    st.sampled_from(["#12abEF", "", "regression", "top-left"]),
)


@given(
    st.sampled_from(sorted(settings_kinds.SETTINGS)),
    st.one_of(
        _STORED_SCALAR,
        st.lists(_STORED_SCALAR, max_size=3),
        st.tuples(st.floats(allow_nan=False), st.floats(allow_nan=False)),
    ),
)
def test_sanitizing_a_stored_setting_twice_changes_nothing(key, value):
    """A value the stored-value check accepts comes back as one it accepts
    unchanged, so a setting restored, saved and restored again holds."""
    try:
        once = settings_kinds.sanitize_session_value(key, value)
    except (ValueError, TypeError, OverflowError):
        return
    assert settings_kinds.sanitize_session_value(key, once) == once


@pytest.mark.parametrize("key", sorted(_FREE_RANGES))
def test_a_restored_colour_range_keeps_its_fractional_ends(key):
    assert settings_kinds.sanitize_session_value(key, [0.5, 2.5]) == (0.5, 2.5)


@pytest.mark.parametrize(
    ("key", "stored", "restored"),
    [
        # Bounded: each end clamped to the slider, ends in order, whole numbers.
        ("global_marker_size_range", [50, -3], (4, 40)),
        ("global_marker_size_range", [12.0, 8.0], (8, 12)),
        # Unbounded: in order, the ends as they were.
        ("global_heatmap_color_range", [3.5, -1.25], (-1.25, 3.5)),
        # A fixation window: whole fixation numbers, in order.
        ("single_fix_range", [7.0, 2], (2, 7)),
    ],
)
def test_a_restored_range_is_ordered_clamped_and_of_its_slider_s_type(
    key, stored, restored
):
    """A settings file can hold a range backwards, out of bounds or written
    as floats; it restores as the sorted tuple its slider writes, with ints
    where the slider takes whole numbers."""
    value = settings_kinds.sanitize_session_value(key, stored)
    assert value == restored
    assert [type(end) for end in value] == [type(end) for end in restored]


def test_a_link_value_at_the_length_limit_reads_and_one_past_it_is_refused():
    limit = settings_kinds.MAX_LINK_VALUE_CHARS
    key, value, _ = settings_kinds.read_link_value("font_family", "x" * limit)
    assert (key, value) == ("global_font_family", "x" * limit)
    with pytest.raises(ValueError, match="longer than"):
        settings_kinds.read_link_value("font_family", "x" * (limit + 1))


@settings(deadline=None)
@given(
    points=st.lists(
        st.tuples(st.floats(0, 1200), st.floats(0, 800), st.floats(1, 5000)),
        min_size=1,
        max_size=12,
    ),
    sigma_px=st.none() | st.floats(1, 200),
)
def test_a_smoothed_heatmap_keeps_the_fixations_unit(points, sigma_px):
    """Its peak is at least the longest fixation, which counts in full where it
    is, and at most the whole dwell time, when every fixation is in one place."""
    x, y, duration = (np.array(column) for column in zip(*points, strict=True))
    peak = plots.smoothed_heatmap_peak(
        pd.DataFrame({"x": x, "y": y, "duration_ms": duration}),
        None,
        metric="duration_ms",
        sigma_px=sigma_px,
    )
    assert peak is not None
    assert duration.max() * (1 - 1e-9) <= peak <= duration.sum() * (1 + 1e-9)


@given(st.lists(st.integers(), min_size=1, max_size=50, unique=True))
def test_plot_history_round_trips_the_last_thirty_edits(values):
    from scanpath_studio.ui.viz_history import Design, PlotHistory

    history = PlotHistory("demo")
    states = [{}] + [{"value": v} for v in values]
    for state in states:
        history.observe(state, Design(), ())
    states = states[-31:]
    for redo, targets in ((False, reversed(states[:-1])), (True, states[1:])):
        for expected in targets:
            keys, restored, _ = history.step(redo=redo)
            assert keys == {"value"} and restored == expected
            history.observe(restored, Design(), ())
        assert history.step(redo=redo) is None


@given(st.lists(_ID_TEXT, min_size=1, max_size=5))
@example(["a\\", "_b"])
@example(["a\\_", ""])
@example(["", "", "x"])
def test_composite_id_round_trips(parts):
    """``split_composite_id`` reads back exactly the parts ``compose_id``
    joined — the property that makes two different readings never share an
    id."""
    composed = data.compose_id(parts)
    assert data.split_composite_id(composed) == parts


@given(st.lists(_ID_TEXT, max_size=3), _ID_TEXT, _ID_TEXT)
def test_composite_id_is_injective(parts, head, tail):
    """Parts that a plain ``_`` join would merge stay apart: re-cutting the
    same characters at different ``_`` boundaries gives a different id."""
    parts = [*parts, f"{head}_{tail}"]
    recut = "_".join(parts).split("_")
    assert recut != parts
    assert data.compose_id(recut) != data.compose_id(parts)


@settings(suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(
        st.tuples(
            st.text(alphabet="ab_\\1", min_size=1, max_size=6),
            st.text(alphabet="ab_\\1", min_size=1, max_size=6),
        ),
        min_size=1,
        max_size=6,
    )
)
def test_trial_id_series_matches_compose_id(rows):
    """The vectorised composite id equals the scalar one, row by row."""
    frame = pd.DataFrame(rows, columns=["block", "item"], dtype=object)
    vectorised = data.trial_id_series(frame, ["block", "item"]).tolist()
    expected = [
        data.compose_id(
            [data.stable_id(pd.Series([part], dtype=object))[0] for part in row]
        )
        for row in rows
    ]
    assert vectorised == expected


@given(st.lists(st.sampled_from([("p", "a"), ("p", "b"), ("q", "a")]), min_size=1))
def test_extract_trial_preserves_source_rows_and_slices_contiguous_readings(keys):
    frame = pd.DataFrame(keys, columns=["participant_id", "trial_id"])
    frame["position"] = np.arange(len(frame))
    frame.index = frame.index // 2  # Source index labels can repeat.
    reading = extract_trial(frame, "p", "a")
    expected = frame[(frame["participant_id"] == "p") & (frame["trial_id"] == "a")]
    pd.testing.assert_frame_equal(reading, expected)
    rows = expected["position"].to_numpy()
    if len(rows) and rows[-1] - rows[0] + 1 == len(rows):
        assert np.shares_memory(
            reading["position"].to_numpy(), frame["position"].to_numpy()
        )


@given(
    st.text(min_size=1, max_size=12),
    st.text(min_size=1, max_size=12),
)
@example(participant="a\\", trial="t")
@example(participant=":", trial="t")
@example(participant="\\:", trial="a:b")
def test_compare_link_value_round_trips(participant, trial):
    """``?compare=`` reads back the reading it named, whatever the ids hold —
    colons and backslashes included."""
    value = url_state.compare_value(participant, trial)
    assert url_state.parse_compare_value(value) == (participant, trial)


_SHARE_TEXT = st.text("abc 12:;/-=\\$#&%'\"<>|Ωאב", min_size=1, max_size=20)


@settings(max_examples=40)
@given(_SHARE_TEXT, _SHARE_TEXT, _SHARE_TEXT)
@example("a:b\\", "A=B", 'O\'Brien & "friends" $x')
def test_both_open_commands_preserve_compared_ids_and_label(participant, trial, label):
    """A pair of IDs is escaped for Share, then for Python or the shell,
    then for a URL. None of those steps should change either ID or the label."""
    from scanpath_studio.figures.view_request import ViewRequest
    from tests.test_app_link import _python_url, _query

    shared = {
        "compare": url_state.compare_value(participant, trial),
        "cmp_b_label_pattern": label,
    }
    code = code_snippet.app_code(
        "Sample data", ViewRequest(participant="p", trial="t"), shared=shared
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCANPATH_STUDIO_PERSIST", "0")
        python = _query(_python_url(code.python))
        argv = shlex.split(code.cli.replace("\\\n", " "))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            cli.main([*argv[1:], "--print"])
    assert _query(output.getvalue().strip()) == python
    assert url_state.parse_compare_value(python["compare"]) == (participant, trial)
    assert python["cmp_b_label_pattern"] == label


_IDS = st.text(min_size=1, max_size=8)
_FIELD_NAMES = st.none() | st.lists(st.text("ab ,-", max_size=4), max_size=3).map(tuple)
_SCOPES = st.one_of(
    st.just(export.AllTrials()),
    st.builds(export.OneParticipant, _IDS),
    st.builds(export.OneText, _IDS),
    st.builds(export.OneTrial, _IDS, _IDS),
    st.lists(st.tuples(_IDS, _IDS), min_size=1, max_size=3).map(export.SomeTrials),
)
_BUNDLES = st.builds(
    export.ExportOptions,
    **dict.fromkeys(
        [
            *FORMAT_FIELDS.values(),
            *TABLE_FIELDS.values(),
            *bundle_snippet._SWITCH_FLAGS,
            "include_plot_config",
        ],
        st.booleans(),
    ),
    **dict.fromkeys(bundle_snippet._LIST_FLAGS, _FIELD_NAMES),
    **dict.fromkeys(["title_pattern", "caption_pattern", "dataset_name"], _IDS),
    table_format=st.sampled_from(["csv", "parquet", "both"]),
    png_scale=st.sampled_from([1, 2, 3, 4]),
    width_mm=st.none() | st.floats(min_value=20, max_value=400),
    dpi=st.sampled_from([150, 300, 600]),
    scope=_SCOPES,
)


@given(_BUNDLES, st.booleans())
def test_the_export_command_asks_for_the_bundle_it_was_written_for(options, explicit):
    """`scanpath-studio export` reads back the bundle its generated flags
    describe, the lists it says it can't name aside."""
    source = code_snippet.SnippetSource(kind=code_snippet.SOURCE_DEMO, label="")
    unsupported: list[str] = []
    argv = [
        *bundle_snippet._scope_cli(options.scope),
        *bundle_snippet._options_cli(source, options, unsupported, explicit=explicit),
    ]
    args = cli._export_parser().parse_args(["--sample", "-o", "bundle.zip", *argv])
    asked = dataclasses.replace(options, **dict.fromkeys(unsupported))
    assert cli._export_options(args) == asked


@given(st.sampled_from(sorted(url_state.SHAREABLE_SOURCES.items())))
def test_a_shared_source_token_opens_the_dataset_it_was_written_for(item):
    """Every ``?source=`` token Share writes reads back as its dataset, as B's
    ``cmp_source`` and, for a dataset every build ships, as A's ``source``."""
    from scanpath_studio.ui import app

    choice, token = item
    assert url_state._source_choice_for_param(token) == choice
    assert url_state._source_choice_for_param(token.upper()) == choice
    if token in {**view_links.BUILTIN_LINK_SOURCES, **url_state.AUTHORING_LINK_SOURCES}:
        assert app._source_token_choice(token) == choice


def test_no_two_shared_datasets_share_a_token():
    tokens = list(url_state.SHAREABLE_SOURCES.values())
    assert len(tokens) == len(set(tokens))


@pytest.mark.parametrize("raw", [":t", "p:", ":", "", None, "pt", "p\\:t"])
def test_a_compare_value_without_both_ids_reads_as_none(raw):
    """No separator, or nothing on one side of it, names no reading."""
    assert url_state.parse_compare_value(raw) is None


_READING = st.tuples(
    st.text(min_size=1, max_size=12),
    st.text(min_size=1, max_size=12),
    st.one_of(st.none(), st.text(min_size=1, max_size=12)),
)


@given(st.lists(_READING, min_size=1, max_size=2))
def test_compare_extras_link_round_trips(extras):
    """C and D on a Share link read back as the readings and screens they
    named, whatever their ids hold."""
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.shared.session_keys import (
        COMPARE_EXTRA_COUNT,
        COMPARE_EXTRA_SLOTS,
        compare_extra_key,
    )

    sender = {
        "_share_selection": {
            "compare": {"participant_id": "b", "trial_id": "t"},
            "compare_extras": [
                ComparedReading(pid, tid, screen, slot=slot)
                for slot, (pid, tid, screen) in zip(
                    COMPARE_EXTRA_SLOTS, extras, strict=False
                )
            ],
        }
    }
    recipient: dict = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(url_state.st, "session_state", sender)
        query, _ = url_state._build_share_query(DEMO_CHOICE)
        patch.setattr(url_state.st, "session_state", recipient)
        url_state._seed_linked_extras(dict(parse_qsl(query)))
    assert recipient[COMPARE_EXTRA_COUNT] == len(extras)
    for slot, (pid, tid, screen) in zip(COMPARE_EXTRA_SLOTS, extras, strict=False):
        value = recipient[compare_extra_key(slot, "trial")]
        assert url_state.parse_compare_value(value) == (pid, tid)
        assert recipient.get(compare_extra_key(slot, "screen_id")) == screen


_ID = st.text(min_size=1, max_size=12)
_WINDOW = st.tuples(st.integers(1, 500), st.integers(0, 50)).map(
    lambda pair: (pair[0], pair[0] + pair[1])
)
_COMPARED = st.builds(
    ComparedReading,
    participant=_ID,
    trial=_ID,
    screen=st.one_of(st.none(), _ID),
    dataset=st.one_of(st.none(), _ID),
    dataset_id=st.one_of(st.none(), _ID),
    canvas=st.one_of(st.none(), st.tuples(st.integers(1, 9999), st.integers(1, 9999))),
    window=st.one_of(st.none(), _WINDOW),
    slot=st.integers(1, 3),
)


@given(st.lists(_COMPARED, min_size=1, max_size=3))
def test_compared_readings_round_trip_through_a_settings_file(readings):
    """B, C and D written to a settings file read back as the readings,
    screens, datasets, canvases and windows they were, numbered by position."""
    from dataclasses import replace

    from scanpath_studio.figures.compared_readings import (
        compared_entries,
        read_compared,
    )

    document = json.loads(json.dumps({"compared": compared_entries(readings)}))
    assert read_compared(document) == tuple(
        replace(reading, slot=slot) for slot, reading in enumerate(readings, start=1)
    )


_V11_READING = st.fixed_dictionaries(
    {"participant_id": _ID, "trial_id": _ID},
    optional={
        "screen_id": st.one_of(st.none(), _ID),
        "source": st.one_of(st.none(), _ID),
        "fixation_window": st.one_of(st.none(), _WINDOW.map(list)),
    },
)


@given(_V11_READING, st.lists(_V11_READING, max_size=2))
def test_a_schema_11_comparison_migrates_to_the_same_readings(second, extras):
    """A schema 11 file's ``compare`` and ``compare_extras`` read as one
    ``compared`` list, B first, and migrating twice changes nothing more."""
    from scanpath_studio.figures.compared_readings import join_compared, read_compared
    from scanpath_studio.figures.settings_document import read_document

    selection = {"participant_id": "a", "trial_id": "t", "compare": second}
    if extras:
        selection["compare_extras"] = extras
    migrated = read_document({"schema": 11, "selection": selection})
    assert "compare" not in migrated["selection"]
    assert "compare_extras" not in migrated["selection"]
    assert read_compared(migrated["selection"]) == tuple(
        ComparedReading.from_entry(entry, slot)
        for slot, entry in enumerate([second, *extras], start=1)
    )
    once = join_compared({"selection": selection})
    assert join_compared(once) == once


@given(*(st.text(min_size=1, max_size=20) for _ in range(3)))
def test_compare_upload_link_recovers_display_name_and_reading(
    name, participant, trial
):
    from scanpath_studio.shared.constants import DATASET_ALIASES_KEY, DEMO_CHOICE
    from scanpath_studio.shared.session_keys import (
        COMPARE_EXTRA_COUNT,
        PENDING_COMPARE_STATE_KEY,
        compare_extra_key,
    )

    sender = {
        "_datasets": {"sender key": {}},
        DATASET_ALIASES_KEY: {"sender key": name},
        "_share_selection": {
            "compare": {
                "source": "sender key",
                "participant_id": participant,
                "trial_id": trial,
            },
            "compare_extras": (
                ComparedReading(trial, participant, slot=2),
                ComparedReading(participant, trial, slot=3),
            ),
        },
    }
    recipient = {
        "_datasets": {"recipient key": {}},
        DATASET_ALIASES_KEY: {"recipient key": name},
    }
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(url_state.st, "session_state", sender)
        query, _ = url_state._build_share_query(DEMO_CHOICE)
        patch.setattr(url_state.st, "session_state", recipient)
        patch.setattr(url_state.st, "query_params", dict(parse_qsl(query)))
        assert url_state.resolve_link_compare_source(DEMO_CHOICE) is None
    assert recipient["cmp_dataset"] == "recipient key"
    assert recipient[PENDING_COMPARE_STATE_KEY] == {
        "participant_id": participant,
        "trial_id": trial,
    }
    assert recipient[COMPARE_EXTRA_COUNT] == 2
    assert [
        url_state.parse_compare_value(recipient[compare_extra_key(slot, "trial")])
        for slot in (2, 3)
    ] == [(trial, participant), (participant, trial)]


@given(st.from_regex(r"[A-Za-z][A-Za-z0-9_-]{0,25}", fullmatch=True))
def test_shared_public_b_survives_a_catalogue_label_change(short):
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui import data_source, dataset_registry

    state = {
        "_share_selection": {
            "compare": {"source": "Old label", "participant_id": "p", "trial_id": "t"},
            "compare_extras": (ComparedReading("p", "u", slot=2),),
        }
    }
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(url_state.st, "session_state", state)
        patch.setattr(dataset_registry, "public_datasets_enabled", lambda: True)
        patch.setattr(
            dataset_registry,
            "public_dataset_registry",
            lambda: {"Old label": {"short": short}},
        )
        query, _ = url_state._build_share_query(DEMO_CHOICE)
        patch.setattr(url_state.st, "query_params", dict(parse_qsl(query)))
        patch.setattr(
            dataset_registry,
            "public_dataset_registry",
            lambda: {"New label": {"short": short}},
        )
        patch.setattr(
            data_source,
            "public_dataset_readiness",
            lambda label, *, refresh: (True, ""),
        )
        assert url_state.resolve_link_compare_source(DEMO_CHOICE) is None
    assert state["cmp_dataset"] == "New label"
    assert state["single_compare2_trial"] == "p:u"


@given(st.booleans(), st.booleans(), st.booleans(), st.booleans())
def test_a_shared_replay_reopens_with_its_layers(animate, fixations, saccades, auto):
    """A link reopens the mode and gaze layers it was shared with, and a
    replay that showed fixations for itself still returns to a static figure
    without them."""
    from scanpath_studio.shared.constants import DEMO_CHOICE

    # Only a replay turns its fixations on for itself, and it shows them.
    auto = auto and animate and fixations
    keys = ("single_animate", "global_show_fixations", "global_show_saccades")
    sender = {
        "_share_selection": {"participant_id": "p", "trial_id": "t"},
        **dict(zip(keys, (animate, fixations, saccades), strict=True)),
        **({"_auto_replay_fixations": True} if auto else {}),
    }
    recipient: dict = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(url_state.st, "session_state", sender)
        query, _ = url_state._build_share_query(DEMO_CHOICE)
        patch.setattr(url_state.st, "session_state", recipient)
        patch.setattr(url_state.st, "query_params", dict(parse_qsl(query)))
        url_state.apply_url_preset()
    assert {k: bool(recipient.get(k)) for k in keys} == {
        k: bool(sender[k]) for k in keys
    }
    assert bool(recipient.get("_auto_replay_fixations")) == auto


@given(
    st.tuples(
        st.integers(min_value=1, max_value=400), st.integers(min_value=1, max_value=400)
    ),
    st.tuples(
        st.integers(min_value=1, max_value=400), st.integers(min_value=1, max_value=400)
    ),
    st.booleans(),
    st.booleans(),
)
def test_a_shared_fixation_window_keeps_its_scope(window, full, chosen, all_trials):
    """A link carries a chosen window and whether it is kept across trials;
    a window kept across trials travels even when it spans this trial."""
    from scanpath_studio.shared.constants import DEMO_CHOICE

    window, full = tuple(sorted(window)), tuple(sorted(full))
    sender = {
        "_share_selection": {
            "participant_id": "p",
            "trial_id": "t",
            "full_fix_range": full,
        },
        "single_fix_range": window,
        "single_fix_range_user_set": chosen,
        "single_fix_range_all_trials": all_trials,
    }
    recipient: dict = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(url_state.st, "session_state", sender)
        query, _ = url_state._build_share_query(DEMO_CHOICE)
        patch.setattr(url_state.st, "session_state", recipient)
        patch.setattr(url_state.st, "query_params", dict(parse_qsl(query)))
        url_state.apply_url_preset()
    assert bool(recipient.get("single_fix_range_all_trials")) == all_trials
    travels = chosen and (all_trials or window != full)
    assert recipient.get("single_fix_range") == (window if travels else None)


@given(
    st.sampled_from([p for p in LEGEND_POSITIONS if p != "auto"]),
    st.sampled_from(LEGEND_ARRANGEMENTS),
    st.one_of(st.none(), st.integers(min_value=1, max_value=500)),
)
def test_legend_spec_round_trips(position, arrangement, size):
    """``legend_<kind>=`` / ``render --legend`` text reads back the legend it
    was written from."""
    spec = {"position": position, "arrangement": arrangement, "size": size}
    parsed = plots.parse_legend_spec(plots.legend_spec_text(spec))
    assert parsed["position"] == position
    assert parsed.get("arrangement", "auto") == arrangement
    assert parsed.get("size") == size


@given(
    st.floats(allow_nan=False, allow_infinity=False, width=32),
    st.floats(allow_nan=False, allow_infinity=False, width=32),
)
def test_float_range_param_is_ordered_and_exact(a, b):
    """A ``lo,hi`` link range reads back its two numbers, low first, in
    either written order."""
    lo, hi = settings_kinds._parse_float_range(f"{a!r},{b!r}")
    assert (lo, hi) == (min(a, b), max(a, b))


# --- Idempotency -----------------------------------------------------------


@given(st.text(alphabet=st.sampled_from("<>/ab= \"'"), max_size=40))
def test_strip_markup_leaves_no_tag_and_is_idempotent(text):
    """Figure text from a link can carry no markup tag, however the tags are
    nested or split around each other."""
    stripped = settings_kinds.strip_markup(text)
    assert settings_kinds._MARKUP_TAG.search(stripped) is None
    assert settings_kinds.strip_markup(stripped) == stripped


_JSON_LEAF = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-10, max_value=10),
    st.floats(allow_nan=False, allow_infinity=False),
    st.text(max_size=6),
)
# Keys released settings files hold, current and since dropped, so generated
# configs exercise the reader on both.
_CONFIG_KEYS = st.sampled_from(
    [
        "show_colorbars",
        "colorbar_orientation",
        "colorbar_tickangle",
        "show_title_caption",
        "fixation_snap_to_word",
        "marker_size_scale",
        "coordinate_grid",
        "compare",
        "animate",
        "fixations",
        "x",
    ]
)
_SECTION = st.dictionaries(_CONFIG_KEYS, _JSON_LEAF, max_size=4)
_CONFIG = st.fixed_dictionaries(
    {},
    optional={
        # A schema this version reads, written each way a version may be; one
        # that is not a whole number is refused (`documents.version_of`), and
        # so is one older than schema 10.
        "schema": st.integers(
            min_value=10, max_value=url_state.PLOT_CONFIG_SCHEMA + 2
        ).flatmap(lambda n: st.sampled_from([n, str(n), float(n)])),
        "coloring": st.one_of(_SECTION, _JSON_LEAF),
        "labels": _SECTION,
        "sizing": st.one_of(_SECTION, _JSON_LEAF),
        "axes": st.one_of(_SECTION, _JSON_LEAF),
        "layers": _SECTION,
        "selection": _SECTION,
        "mode": _SECTION,
        "annotations": st.lists(_JSON_LEAF, max_size=2),
    },
)


@given(_CONFIG)
def test_settings_migration_is_pure_and_idempotent(config):
    """Migrating a settings file never edits the caller's dict, lands on the
    current schema, and a second pass changes nothing — so a file saved
    after it was opened restores the same figure."""
    before = copy.deepcopy(config)
    migrated, note = url_state._migrate_plot_config(config)
    assert config == before
    if note is None:
        assert migrated["schema"] == url_state.PLOT_CONFIG_SCHEMA
        again, again_note = url_state._migrate_plot_config(migrated)
        assert again_note is None
        assert again == migrated
    # Whatever came in as JSON goes back out as JSON.
    json.dumps(migrated)


@given(
    st.lists(
        st.tuples(
            _ID_TEXT,
            st.text(max_size=30),
            st.booleans(),
            st.lists(st.integers(1, 1000), max_size=5),
            st.dictionaries(
                st.integers(1, 9),
                st.tuples(*[st.floats(1, 1200)] * 4),
                min_size=1,
                max_size=3,
            ),
        ),
        min_size=1,
        max_size=4,
    )
)
def test_authored_trials_round_trip_including_unfinished_readings(readings):
    """Equal local fixation IDs survive a round trip across several passages."""
    trials = [
        authored_trials.AuthoredTrial(
            text,
            {
                **authoring.DEFAULT_LAYOUT,
                "right_to_left": int(rtl),
                authoring.WORD_BOXES: moved,
            },
            pd.DataFrame({"duration_ms": durations, "x": 210, "y": 40}),
            trial_id=f"trial-{i}",
            text_id=f"text-{i}",
            trial_name=name,
        )
        for i, (name, text, rtl, durations, moved) in enumerate(readings)
    ]
    payload = authored_trials.trials_json(trials)
    restored = authored_trials.parse_trials(payload)
    assert json.loads(authored_trials.trials_json(restored)) == json.loads(payload)
    assert [trial.layout for trial in restored] == [trial.layout for trial in trials]


# Every versioned JSON file a user holds, as `documents.decode` reads it.
_DOCUMENT_FORMATS = st.sampled_from(
    [
        settings_document.SETTINGS_FILE,
        presets.DESIGNS_FILE,
        authoring.AUTHORING_FILE,
        authored_trials.TRIALS_FILE,
        analysis_recipe.ANALYSIS_RECIPE,
        cohort_audit.COHORT_SNAPSHOT,
        persistence.RECOVERY_CACHE,
        eyelink.STUDY_MANIFEST,
        annotations_file._FORMAT,
    ]
)
_JSON_VALUE = st.recursive(
    _JSON_LEAF,
    lambda inner: (
        st.lists(inner, max_size=3)
        | st.dictionaries(st.text(max_size=6), inner, max_size=3)
    ),
    max_leaves=8,
)
# A document's body: keys the migrations read, so they are exercised, and any
# other — never the envelope's own.
_DOCUMENT_BODY = st.dictionaries(
    st.one_of(
        st.sampled_from(["designs", "layout", "layers", "sizing", "axes", "mode"]),
        st.text(max_size=8),
    ).filter(lambda key: key not in {"kind", "schema", "version", "app"}),
    _JSON_VALUE,
    max_size=4,
)


@given(_DOCUMENT_FORMATS, _DOCUMENT_BODY, st.one_of(st.none(), st.text(max_size=6)))
def test_a_written_document_reads_back_as_written(fmt, body, app):
    """What a writer stamps with `envelope` reads back unchanged: a current
    document goes through no migration."""
    written = documents.envelope(fmt, body, app=app)
    assert documents.decode(fmt, json.loads(json.dumps(written))) == written


@given(
    _DOCUMENT_FORMATS,
    _DOCUMENT_BODY,
    st.sets(st.sampled_from(["kind", "schema", "version", "app"]), min_size=1),
    _JSON_VALUE,
    st.one_of(st.none(), st.text(max_size=6)),
)
def test_a_body_never_overwrites_the_envelope(fmt, body, keys, value, app):
    """A body that supplies a header key the envelope writes is refused,
    and the caller's body is left as it was; one that supplies only keys the
    header leaves out is written beneath it."""
    body = {**body, **dict.fromkeys(keys, value)}
    before = copy.deepcopy(body)
    header = {fmt.version_key} | ({"kind"} if fmt.kind is not None else set())
    header |= {"app"} if app is not None else set()
    if header & keys:
        with pytest.raises(ValueError, match="header"):
            documents.envelope(fmt, body, app=app)
    else:
        written = documents.envelope(fmt, body, app=app)
        assert {k: written[k] for k in body} == body
    assert body == before


@given(
    _DOCUMENT_FORMATS,
    _DOCUMENT_BODY,
    st.one_of(
        st.integers(min_value=-2, max_value=12),
        _JSON_LEAF,
        st.sampled_from([float("inf"), float("-inf"), float("nan"), "9" * 5000]),
    ),
)
def test_reading_a_document_never_edits_it_and_a_second_read_changes_nothing(
    fmt, body, version
):
    """Whatever version a document says, reading it leaves the caller's copy
    as it was, and reading what came out again changes nothing — so a file
    saved after it was opened restores what it held."""
    payload = {**body, **documents.envelope(fmt, {}), fmt.version_key: version}
    before = copy.deepcopy(payload)
    try:
        once = documents.decode(fmt, payload)
    except documents.DocumentError:
        return
    assert payload == before
    assert documents.decode(fmt, once) == once


@given(_DOCUMENT_FORMATS, _DOCUMENT_BODY, st.integers(min_value=1, max_value=10**6))
def test_a_document_from_a_newer_version_is_refused_or_flagged(fmt, body, ahead):
    """A newer version's document is never read silently: it is refused, or
    read for what this version knows of it with the format's note."""
    payload = {
        **body,
        **documents.envelope(fmt, {}),
        fmt.version_key: fmt.version + ahead,
    }
    notes: list[str] = []
    if fmt.newer_note is None:
        with pytest.raises(documents.DocumentError, match="newer version"):
            documents.decode(fmt, payload, notes)
    else:
        assert documents.decode(fmt, payload, notes) == payload
        assert notes == [fmt.newer_note]


@given(_DOCUMENT_FORMATS, _DOCUMENT_BODY, st.integers(min_value=1, max_value=10**6))
def test_a_document_older_than_its_format_reads_is_refused_or_read_unversioned(
    fmt, body, behind
):
    """A document from before the oldest version a format reads is refused as
    older, with the format's advice, when the format has some; otherwise it is
    read exactly like the same document without a version."""
    oldest = fmt.version - len(fmt.migrations)
    payload = {**body, **documents.envelope(fmt, {}), fmt.version_key: oldest - behind}
    if fmt.older_note is not None:
        with pytest.raises(documents.DocumentError, match="older version") as refused:
            documents.decode(fmt, payload)
        assert refused.value.older and fmt.older_note in str(refused.value)
        return

    def read(document):
        try:
            return documents.decode(fmt, document)
        except documents.DocumentError as exc:
            assert not exc.older
            return str(exc)

    unversioned = {k: v for k, v in payload.items() if k != fmt.version_key}
    assert read(payload) == read(unversioned)


@given(_DOCUMENT_FORMATS, st.integers(min_value=0, max_value=2**53))
def test_a_version_reads_as_the_same_number_however_it_is_written(fmt, version):
    """A version written as a number, a string of digits or a whole float is
    the same version, so a file whose writer quoted it reads as it says."""
    for written in (version, str(version), float(version)):
        assert documents.version_of(fmt, {fmt.version_key: written}) == version


# --- Invariants ------------------------------------------------------------


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["t1", "t2"]),
            st.sampled_from(["a", "b"]),
            st.sampled_from(["L", "R", None]),
            st.one_of(st.none(), st.integers(min_value=0, max_value=5)),
        ),
        min_size=1,
        max_size=30,
    )
)
def test_samples_are_numbered_in_recorded_order_within_their_group(rows):
    """Each reading, screen and eye numbers its samples 1 … n, in the order
    of their clock, every sample counted, whatever order the table holds."""
    from scanpath_studio.figures.chart_axes import with_sample_index
    from scanpath_studio.shared.constants import SAMPLE_INDEX

    samples = pd.DataFrame(
        rows, columns=["trial_id", "screen_id", "eye", "timestamp_ms"]
    ).assign(participant_id="p", x=np.nan)
    samples["timestamp_ms"] = samples["timestamp_ms"].astype(float)
    numbered = with_sample_index(samples)
    keys = ["participant_id", "trial_id", "screen_id", "eye"]
    for _, group in numbered.groupby(keys, dropna=False):
        assert sorted(group[SAMPLE_INDEX]) == list(range(1, len(group) + 1))
        clock = group["timestamp_ms"].fillna(np.inf).to_numpy()
        ranked = group[SAMPLE_INDEX].to_numpy()
        assert all(
            (clock[i] < clock[j]) <= (ranked[i] < ranked[j])
            for i in range(len(group))
            for j in range(len(group))
        )


@given(
    st.lists(st.integers(min_value=1, max_value=200), min_size=1, max_size=12),
    st.integers(min_value=0, max_value=400),
    st.integers(min_value=10, max_value=60),
    st.data(),
)
def test_tiling_boxes_hold_each_point_exactly_once(widths, left, height, draw):
    """On a line of boxes that share their edges, every point on the line is
    in exactly one box — a fixation is counted towards one word, never two
    and never none — and a point off the line is in none."""
    x0 = left + np.concatenate([[0], np.cumsum(widths)[:-1]]).astype(float)
    x1 = x0 + np.asarray(widths, dtype=float)
    y0 = np.full(len(widths), 100.0)
    y1 = y0 + height
    # Mostly whole pixels and box edges — EyeLink reports integer positions,
    # and the shared edges are where an off-by-one in the rule would show.
    lo, hi = left - 50, int(x1[-1]) + 50
    px = draw.draw(
        st.one_of(
            st.sampled_from([*x0, x1[-1]]),
            st.integers(min_value=lo, max_value=hi),
            st.floats(min_value=lo, max_value=hi),
        )
    )
    py = draw.draw(
        st.one_of(
            st.sampled_from([100.0, 100.0 + height]),
            st.floats(min_value=50, max_value=200),
        )
    )
    hits = measures.word_box_contains(
        np.array([[px]]), np.array([[py]]), (x0, y0, x1, y1)
    ).sum()
    on_line = (x0[0] <= px < x1[-1]) and (100.0 <= py < 100.0 + height)
    assert hits == (1 if on_line else 0)


# A reading's screens, each a word count; every screen numbers its words from 0
# and is read at least once (a screen with no fixations is refused on load).
_SCREEN_LAYOUTS = st.lists(
    st.integers(min_value=1, max_value=4), min_size=1, max_size=3
)


@given(
    st.lists(_SCREEN_LAYOUTS, min_size=1, max_size=3),
    st.booleans(),
    st.data(),
)
@settings(max_examples=40)
def test_word_metrics_name_every_word_once(readings, screened, draw):
    """Every word of the input has exactly one row of measures, found by the
    words' own key — participant, trial, the screen when there is one, word —
    so the measures merge back one-to-one, however the screens repeat ids."""
    from scanpath_studio import api
    from scanpath_studio.dataio.multipart import (
        SCREEN_ID,
        SCREEN_INDEX,
        grouping_columns,
    )

    if not screened:
        readings = [layout[:1] for layout in readings]
    word_rows, fixation_rows = [], []
    clock = 0
    for reading, layout in enumerate(readings):
        trial = f"t{reading}"
        for number, n_words in enumerate(layout, start=1):
            screen = {SCREEN_ID: f"s{number}", SCREEN_INDEX: number}
            word_rows += [
                dict(
                    participant_id="p",
                    trial_id=trial,
                    **screen,
                    word_id=word,
                    text=f"w{word}",
                    x=10.0 + 50 * word,
                    y=100.0,
                    width=50.0,
                    height=20.0,
                    line_idx=1,
                )
                for word in range(n_words)
            ]
            for word in draw.draw(
                st.lists(
                    st.integers(min_value=0, max_value=n_words - 1),
                    min_size=1,
                    max_size=4,
                )
            ):
                clock += 200
                fixation_rows.append(
                    dict(
                        participant_id="p",
                        trial_id=trial,
                        **screen,
                        timestamp_ms=float(clock),
                        duration_ms=150.0,
                        x=35.0 + 50 * word,
                        y=110.0,
                        word_id=word,
                    )
                )
    words = pd.DataFrame(word_rows)
    fixations = pd.DataFrame(fixation_rows)
    if not screened:
        words = words.drop(columns=[SCREEN_ID, SCREEN_INDEX])
        fixations = fixations.drop(columns=[SCREEN_ID, SCREEN_INDEX])
    words, fixations = api.load_scanpath_data(words, fixations, names="canonical")

    metrics = api.compute_word_metrics(words, fixations)

    key = grouping_columns(words, include_word=True)
    assert (SCREEN_ID in key) == screened
    screen_columns = {SCREEN_ID, SCREEN_INDEX}
    assert screen_columns & set(metrics.columns) == (
        screen_columns if screened else set()
    )
    merged = words[key].merge(
        metrics[key], on=key, how="outer", validate="one_to_one", indicator=True
    )
    assert len(merged) == len(words)
    assert merged["_merge"].eq("both").all()


@pytest.mark.parametrize("value", ["1e309", "nan", "-inf"])
def test_non_finite_range_is_refused(value):
    with pytest.raises(ValueError, match="not a finite number"):
        settings_kinds._parse_float_range(f"0,{value}")


@given(st.text(min_size=1), st.text(min_size=1))
def test_upload_reference_survives_a_new_label_and_name_reuse(old, new):
    from scanpath_studio.dataio.dataset_identity import (
        dataset_share_id,
        resolve_dataset_reference,
    )
    from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

    session = {"_datasets": {"first": {}}}
    identifier = dataset_share_id(session, "first")
    session[DATASET_ALIASES_KEY] = {"first": new, "second": old}
    session["_datasets"]["second"] = {}
    assert resolve_dataset_reference(session, old, identifier) == "first"
    assert dataset_share_id(session, "first") == identifier


@given(st.lists(st.tuples(_ID_TEXT, _ID_TEXT), max_size=8))
def test_publication_recipe_preserves_panel_order_and_wording(labels):
    from scanpath_studio.figures import publication

    sources = [
        {"id": str(i), "title": title, "figure": {"data": [], "layout": {}}}
        for i, (title, _) in enumerate(labels)
    ]
    doc = publication.project(sources)
    for panel, (_, caption) in zip(doc["panels"], labels):
        panel["labels"] = [dict(x=0, y=2, dx=0, dy=1, text=caption)]
    restored = json.loads(publication.render(doc, "json"))
    publication.validate_project(restored)
    assert restored == doc


@given(
    st.lists(st.text(alphabet='ab,"\n', max_size=6), min_size=1, max_size=5),
)
def test_a_header_line_ends_where_the_csv_module_ends_its_record(cells):
    """The header line is cut at its first newline outside quotes, as the
    csv module writes and reads it, in one pass over the text."""
    import csv
    import io

    from scanpath_studio.dataio.data import _unquoted_line_end

    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerow(cells)
    record = buf.getvalue()
    text = record + "next\n"
    assert _unquoted_line_end(text, '"', "\n") == len(record) - 1
    assert _unquoted_line_end(text.encode(), b'"', b"\n") == len(record.encode()) - 1


@given(
    st.lists(st.text(min_size=1, max_size=8), min_size=1, max_size=45, unique=True),
    st.data(),
)
def test_a_category_keeps_its_colour_in_every_figure_of_its_dataset(vocabulary, data):
    """Assigned over the dataset's labels, a category wears the colour the whole
    vocabulary gives it whatever subset a figure shows and in whatever order; up
    to the palette's size every pair is palette-far apart, and a label the
    vocabulary lacks takes a colour none of the vocabulary's has."""
    from itertools import combinations

    shown = data.draw(st.lists(st.sampled_from(vocabulary), unique=True))
    stranger = data.draw(
        st.text(min_size=1, max_size=8).filter(lambda t: t not in vocabulary)
    )
    whole = plots._category_color_map(vocabulary)
    figure = plots._category_color_map(
        [*shown, stranger, None], vocabulary=vocabulary[::-1]
    )
    assert all(figure[label] == whole[label] for label in shown)
    colors = [whole[label] for label in vocabulary]
    assert len(set(colors)) == len(colors)
    assert figure[stranger] not in colors
    if len(vocabulary) <= len(plots._CATEGORY_PALETTE):
        labs = [plots._color_lab(color) for color in colors]
        assert all(math.dist(a, b) >= 23 for a, b in combinations(labs, 2))


@given(
    requested=st.text(min_size=1, max_size=120).filter(str.strip),
    taken=st.lists(st.text(max_size=90), max_size=8),
    max_chars=st.integers(min_value=8, max_value=80),
)
def test_a_dataset_name_is_free_and_fits(requested, taken, max_chars):
    """One rule names an upload, a saved drawing and a renamed built-in: the
    name differs (ignoring case) from every name in use, and fits the field."""
    from scanpath_studio.dataio.dataset_identity import unique_name

    name = unique_name(requested, taken, max_chars=max_chars)
    assert name.strip()
    assert len(name) <= max_chars
    assert name.casefold() not in {t.casefold() for t in taken}
    if requested.strip()[:max_chars].rstrip().casefold() not in {
        t.casefold() for t in taken
    }:
        assert name == requested.strip()[:max_chars].rstrip()


_COLUMN = st.text(max_size=12)


@given(
    schema=st.dictionaries(
        st.text(min_size=1, max_size=12),
        st.one_of(st.none(), _COLUMN, st.lists(_COLUMN, min_size=1, max_size=3)),
        min_size=1,
        max_size=5,
    )
)
def test_a_mapping_written_into_a_command_reads_back(schema):
    """Share → Code writes each table's mapping as a flag (A's `--word-schema`,
    B's `--compare-word-schema` / `--compare-fixation-schema`); `render` reads the
    same mapping back, whatever the field and column names hold."""
    import shlex

    from scanpath_studio import api, cli
    from scanpath_studio.figures import code_snippet as cs

    state = cs.ViewRequest(
        mode=Mode.COMPARISON,
        settings=api.figure_options("comparison"),
        participant="p1",
        trial="t1",
        compare=cs.Comparison(
            b=ComparedReading(
                participant="p2",
                trial="t2",
                dataset="Pilot",
                files=ReadingFiles(
                    schemas={"word_schema": schema, "fixation_schema": schema}
                ),
            )
        ),
    )
    source = cs.SnippetSource(
        kind=cs.SOURCE_FILES,
        label="files",
        options={"words": ["w.csv"], "fixations": ["f.csv"], "word_schema": schema},
    )
    command = cs.reproduction_code(source, state).cli
    args = cli._render_parser().parse_args(
        shlex.split(command.replace(" \\\n", " "))[2:]
    )
    for attr in ("word_schema", "compare_word_schema", "compare_fixation_schema"):
        assert cli._parse_schema_arg(getattr(args, attr), attr) == schema


@given(
    st.dictionaries(
        st.tuples(st.sampled_from(["p1", "p2", "p3"]), st.sampled_from(["t1", "t2"])),
        st.dictionaries(
            st.sampled_from(["s1", "s2"]),
            st.lists(st.sampled_from(["a", "b", "c", ""]), min_size=1, max_size=4),
            min_size=1,
        ),
        min_size=1,
    ),
    st.integers(min_value=0, max_value=2**32 - 1),
)
def test_the_stimuli_table_shows_each_screen_as_each_reader_saw_it(seen, seed):
    """Every reading's own words of a screen are in the passage: once, when all
    its readings saw the same words under the same ids, else once per version
    under the participants who saw it — the one most of them saw first, and a
    participant who saw two versions named with each trial. Blank cells show
    nothing and tell no versions apart. The order of the word rows changes
    nothing."""
    import uuid

    from scanpath_studio.dataio.dataset_overview import STIMULUS_VERSIONS_COLUMN
    from scanpath_studio.ui.data_page import (
        _build_stimuli_table_cached,
    )

    words = pd.DataFrame(
        [
            {
                "participant_id": reader,
                "trial_id": trial,
                "text_id": "x",
                "screen_id": screen,
                "screen_index": int(screen[1]),
                "word_id": position,
                "line_idx": 0,
                "text": word,
            }
            for (reader, trial), screens in seen.items()
            for screen, words in screens.items()
            for position, word in enumerate(words, start=1)
        ]
    )

    def build(frame: pd.DataFrame) -> pd.DataFrame:
        # A fresh cache key: the second call must compute, not recall the first.
        return _build_stimuli_table_cached(frame, cache_key=str(uuid.uuid4()))

    table = build(words)
    shuffled = words.sample(frac=1, random_state=seed).reset_index(drop=True)
    pd.testing.assert_frame_equal(table, build(shuffled))

    screens = sorted({screen for own in seen.values() for screen in own})
    pieces, differing, n_words = [], [], 0
    for screen in screens:
        # A version: the shown words of a reading, keyed by their ids.
        version_of = {
            reading: tuple((i, w) for i, w in enumerate(own[screen], start=1) if w)
            for reading, own in seen.items()
            if screen in own
        }
        versions = set(version_of.values())
        split = {
            reader
            for reader, _ in version_of
            if len({v for (r, _), v in version_of.items() if r == reader}) > 1
        }
        ranked = []
        for version in versions:
            readings = [r for r, v in version_of.items() if v == version]
            labels = sorted({f"{r} ({t})" if r in split else r for r, t in readings})
            ranked.append((-len({r for r, _ in readings}), labels[0], labels, version))
        ranked.sort(key=lambda item: (item[0], item[1], ", ".join(item[2])))
        texts = [" ".join(w for _, w in version) for *_, version in ranked]
        if len(versions) > 1:
            note = (
                "; some differ only in word ids" if len(set(texts)) < len(texts) else ""
            )
            differing.append(f"{screen} ({len(versions)} versions{note})")
        n_words += len(ranked[0][3])
        for (_, _, labels, _), text in zip(ranked, texts, strict=True):
            label = [screen, f"seen by {', '.join(labels)}"][: 1 + (len(versions) > 1)]
            marked = len(screens) > 1 or len(versions) > 1
            marker = f"[{' · '.join(label)}]" if marked else ""
            pieces.append(" ".join(p for p in (marker, text) if p))
    row = table.iloc[0]
    assert row["Text"] == " ".join(pieces)
    assert row["# Words"] == n_words
    assert row.get(STIMULUS_VERSIONS_COLUMN, "") == ", ".join(differing)


@given(
    st.dictionaries(
        st.sampled_from(["p1", "p2", "p3"]),
        st.lists(
            st.tuples(st.sampled_from(["a", "b", "c", ""]), st.booleans()),
            min_size=1,
            max_size=5,
        ),
        min_size=1,
    ),
    st.integers(min_value=0, max_value=2**32 - 1),
)
def test_the_stimuli_table_never_folds_words_without_an_id(seen, seed):
    """A blank word id names no word: every shown word without one is a word of
    its own, after its line's numbered words, top to bottom and left to right
    even where ``line_idx`` is one value for every row, as in many IA exports.
    Readings that saw the same words at the same places share a version. The
    order of the word rows changes nothing."""
    import uuid

    from scanpath_studio.ui.data_page import (
        _build_stimuli_table_cached,
    )

    words = pd.DataFrame(
        [
            {
                "participant_id": reader,
                "trial_id": "t1",
                "text_id": "x",
                "word_id": position if numbered else np.nan,
                "line_idx": 0,
                # Two words to a row of the screen, the next row further down.
                "x": 10.0 * (position % 2),
                "y": 30.0 * (position // 2),
                "text": word,
            }
            for reader, own in seen.items()
            for position, (word, numbered) in enumerate(own, start=1)
        ]
    )

    def build(frame: pd.DataFrame) -> pd.DataFrame:
        # A fresh cache key: the second call must compute, not recall the first.
        return _build_stimuli_table_cached(frame, cache_key=str(uuid.uuid4()))

    table = build(words)
    shuffled = words.sample(frac=1, random_state=seed).reset_index(drop=True)
    pd.testing.assert_frame_equal(table, build(shuffled))

    def passage(own) -> list[str]:
        numbered = [w for w, has_id in own if w and has_id]
        return numbered + [w for w, has_id in own if w and not has_id]

    def version(own) -> tuple:
        ids = tuple((i, w) for i, (w, has_id) in enumerate(own, 1) if w and has_id)
        return ids, tuple(w for w, has_id in own if w and not has_id)

    versions = {version(own) for own in seen.values()}
    groups = aggregation.word_versions(words, "text_id", "x") or [
        tuple((participant, "t1") for participant in seen)
    ]
    assert len(groups) == len(versions)
    for group in groups:
        assert len({version(seen[reader]) for reader, _ in group}) == 1
    row = table.iloc[0]
    if len(versions) == 1:
        assert row["Text"] == " ".join(passage(next(iter(seen.values()))))
    for own in seen.values():
        assert " ".join(passage(own)) in row["Text"]
    assert row["Text"].count("seen by") == (len(versions) if len(versions) > 1 else 0)


_DIALOG_KINDS = typing.get_args(dialogs.OpenDialog)
_START_RUN = "start run"


@given(
    st.lists(
        st.one_of(
            st.one_of(*(st.builds(kind) for kind in _DIALOG_KINDS)),
            st.lists(st.sampled_from(_DIALOG_KINDS), max_size=2).map(tuple),
            st.just(_START_RUN),
        ),
        max_size=12,
    )
)
def test_one_dialog_is_armed_and_no_click_drops_a_post_load_check(steps):
    """Arming replaces whatever was armed, so a run never has two dialogs to
    open, and ``close(kinds)`` closes the armed one only when it is of those
    kinds — the editor's own close never shuts another view's dialog. A
    post-load check is never lost to a click: displaced, it waits, and the
    first run that starts with nothing armed arms it again; only its own close
    or a newer check ends it."""
    state: dict = {}
    expected = None
    check = None  # the latest post-load check, until it is closed
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(dialogs.st, "session_state", state)
        for step in steps:
            if step == _START_RUN:
                dialogs.start_run()
                if expected is None and check is not None:
                    expected = check
            elif isinstance(step, tuple):
                dialogs.close(*step)
                if not step or isinstance(expected, step):
                    if expected == check:
                        check = None
                    expected = None
            else:
                dialogs.arm(step)
                if isinstance(step, dialogs.LoadedDialog):
                    check = step
                expected = step
            waiting = state.get(dialogs.WAITING_DIALOG_KEY)
            assert dialogs.armed() == expected
            assert waiting in (None, check)
            assert check is None or check in (expected, waiting)
            assert set(state) <= {dialogs.OPEN_DIALOG_KEY, dialogs.WAITING_DIALOG_KEY}


class _RecordingHost:
    """Stands in for a Streamlit container: keeps the weights a row asks for."""

    def __init__(self) -> None:
        self.weights: list[float] = []

    def columns(self, weights, **_kwargs):
        self.weights = list(weights)
        return [self] * len(self.weights)

    def markdown(self, *_args, **_kwargs) -> None:
        pass


@given(
    st.floats(min_value=0.05, max_value=0.95),
    st.lists(st.floats(min_value=0.01, max_value=100.0), min_size=1, max_size=6),
)
def test_a_rows_fields_share_what_its_title_leaves_in_its_split_s_proportions(
    label_width, split
):
    """Every rail row's title column is the same width whatever its fields, so
    a popover's fields line up under one another."""
    from scanpath_studio.ui.fields import row

    host = _RecordingHost()
    fields = row(host, "Title", label_width=label_width, split=split)
    title, *weights = host.weights
    assert len(fields) == len(split)
    assert title == label_width
    assert math.isclose(title + sum(weights), 1.0)
    for weight, share in zip(weights, split, strict=True):
        assert math.isclose(weight / (1.0 - label_width), share / sum(split))


@given(
    st.floats(min_value=0.05, max_value=0.95),
    st.floats(min_value=0.05, max_value=0.95),
)
def test_a_grouped_rows_caption_and_group_title_share_the_title_column(
    label_width, section_share
):
    """A titled group's row splits the title column between the group's title
    and its caption, so its field lines up under the plain rows' fields."""

    host = _RecordingHost()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(rail_form, "_HERE", host)
        rail_form.Form(label_w=label_width).sub(
            "Caption", section="Group", section_share=section_share
        )
    section, caption, field = host.weights
    assert math.isclose(section + caption, label_width)
    assert math.isclose(field, 1.0 - label_width)


@given(
    st.data(),
    st.integers(min_value=-3, max_value=12),
    st.lists(st.sampled_from([-1, 1]), max_size=12),
    st.booleans(),
)
def test_back_and_next_stay_within_a_guides_steps(data, stored, moves, local_files):
    """Every guide — the sample replay, each task guide, the setup guide —
    starts from any stored step (one left over from a build that drew more
    cards, or fewer) on a card it shows, and Back and Next then move one card
    at a time, stopping at the first and the last. The progress line counts
    the add screen's parts in the setup guide, and cards everywhere else."""
    from scanpath_studio.ui import tour

    guide = data.draw(
        st.sampled_from([tour.SAMPLE_GUIDE, tour.SETUP_GUIDE, *tour.TUTORIALS])
    )
    # Named here, not read from the module: these keys are the guides' state.
    key = {
        tour.GuideKind.TOUR: "tour_step",
        tour.GuideKind.WIZARD: "wizard_guide_step",
    }.get(guide.kind)
    state: dict[str, object] = (
        {"tutorial_progress": {guide.id: stored}} if key is None else {key: stored}
    )

    def written() -> object:
        if key is not None:
            return state[key]
        progress = state["tutorial_progress"]
        assert isinstance(progress, dict)
        return progress[guide.id]

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCANPATH_LOCAL_FS", "1" if local_files else "0")
        patch.setattr(tour.st, "session_state", state)
        # Opening a step's view is navigation, not counting.
        patch.setattr(tour, "_open_surface", lambda surface: None)
        steps = tour.steps_of(guide)
        parts = [step for step in steps if step.part]
        expected = max(0, min(stored, len(steps) - 1))
        for delta in (0, *moves):
            expected = max(0, min(expected + delta, len(steps) - 1))
            if delta:
                tour._move(guide, delta)
                # Stored on a card it shows, not only read back clamped.
                assert written() == expected
            assert tour._position(guide) == expected
            text = tour._progress_text(steps, expected)
            if not parts:
                assert text == f"Step {expected + 1} of {len(steps)}"
            elif steps[expected].part:
                number = parts.index(steps[expected]) + 1
                assert text == f"Part {number} of {len(parts)}"
            else:
                assert "Part" not in text


# --- ✏️ Edit dataset gives what ➕ Add dataset gives -----------------------------

#: A reader's two fixations tables' worth of columns, and the Words table of a
#: three-word text: each field has more than one column it could map to.
_EDIT_FIXATIONS = pd.DataFrame(
    {
        "subj": ["p1", "p1", "p1", "p2"],
        "tr": ["t1", "t1", "t2", "t1"],
        "fx": [10.0, 20.0, 30.0, 40.0],
        "fy": [11.0, 21.0, 31.0, 41.0],
        "dur": [100, 150, 200, 250],
        "dwell": [111, 222, 333, 444],
        "block": ["b1", "b1", "b2", "b2"],
    }
)
_EDIT_WORDS = pd.DataFrame(
    {
        "subj": ["p1"] * 3 + ["p2"] * 3,
        "tr": ["t1"] * 6,
        "item": ["i1"] * 6,
        "ia": [1, 2, 3] * 2,
        "word": ["The", "cat", "sat"] * 2,
        "label": ["THE", "CAT", "SAT"] * 2,
        "x": [0.0, 60.0, 120.0] * 2,
        "y": [0.0] * 6,
        "w": [50.0] * 6,
        "h": [20.0] * 6,
    }
)
#: Each mapped field's column in the frame normalization stores.
_CANONICAL = {
    "participant": "participant_id",
    "trial": "trial_id",
    "x": "x",
    "y": "y",
    "duration": "duration_ms",
    "word_id": "word_id",
    "text": "text",
    "width": "width",
    "height": "height",
    "text_id": "text_id",
}


def _edited_and_added(raw, first, second, kept, kind):
    """``(added, edited)``: the table added with ``second``, and the table added
    with ``first`` then edited to ``second``, as the editor stores it.

    The editor offers the stored frame's columns: a column the first mapping
    used for one field under that field's name, any other kept column under
    its own. A column the stored frame no longer has can't be picked, and a
    kept column is one the add's own picker offered, so not one the first
    mapping used. The add keeps what the stored dataset already held: a part
    of the first mapping's composite Trial ID that no other field mapped is
    there under its own name, and the edit keeps it."""

    def normalize(frame, schema, **kwargs):
        return data.normalize(TableKind(kind), frame, schema, **kwargs).frame

    used = {c for col in first.values() for c in data.trial_mapping_columns(col)}
    parts = data.trial_mapping_columns(first["trial"])
    copies = {
        c
        for field, col in first.items()
        if field != "trial"
        for c in data.trial_mapping_columns(col)
    }
    kept = set(kept) - used
    if len(parts) > 1:
        kept |= set(parts) - copies
    stored = normalize(
        raw, first, keep_columns=data.compute_keep_columns(first, keep_columns=kept)
    )
    names = {}
    for field, column in first.items():
        if isinstance(column, str):
            names.setdefault(column, _CANONICAL[field])

    # What the stored frame holds, from the inputs: each used column under its
    # field's name, the kept columns and a composite's parts under their own.
    available = set(names.values()) | kept | (set(parts) if len(parts) > 1 else set())

    def stored_name(column):
        if isinstance(column, list):
            return [stored_name(c) for c in column]
        name = names.get(column, column)
        assume(name in available)
        assert name in stored.columns, name
        return name

    remap = {f: stored_name(c) for f, c in second.items()}
    added = normalize(
        raw, second, keep_columns=data.compute_keep_columns(second, keep_columns=kept)
    )
    edited = data.remap_normalized_frame(
        stored, remap, kind=kind, stored_schema=first
    ).frame
    return added.reset_index(drop=True), edited.reset_index(drop=True)


def _with_paragraphs(raw: pd.DataFrame, paragraphs: bool) -> pd.DataFrame:
    """``raw`` with a OneStop-style ``unique_paragraph_id`` column, when asked:
    the add keeps it, and it is the text id where no Text ID is mapped."""
    if not paragraphs:
        return raw
    return raw.assign(unique_paragraph_id=raw["tr"].map({"t1": "p1", "t2": "p2"}))


def _same_dataset(added: pd.DataFrame, edited: pd.DataFrame, trial) -> None:
    """Every column both have holds the same values, and the edit has no
    column the add lacks. An add keeps a composite id's parts under their
    files' names, which the edit holds under their stored ones; no other
    column may be in the add and not the edit."""
    parts = set(trial) if isinstance(trial, list) else set()
    assert set(edited.columns) <= set(added.columns)
    assert set(added.columns) - set(edited.columns) <= parts
    shared = sorted(set(added.columns) & set(edited.columns))
    pd.testing.assert_frame_equal(added[shared], edited[shared], check_dtype=False)


_FIX_TRIALS = ["tr", "block", ["subj", "block"], ["tr", "block"]]


@given(
    was=st.sampled_from(_FIX_TRIALS),
    trial=st.sampled_from(_FIX_TRIALS),
    duration=st.sampled_from(["dur", "dwell"]),
    paragraphs=st.booleans(),
)
def test_an_edited_fixations_mapping_gives_what_adding_with_it_gives(
    was, trial, duration, paragraphs
):
    """Changing a dataset's mapping in ✏️ Edit dataset re-derives its stored
    frame; adding the same files with the new mapping normalizes them afresh.
    Both are the same readings, with the same values."""
    first = {
        "participant": "subj",
        "trial": was,
        "x": "fx",
        "y": "fy",
        "duration": "dur",
    }
    second = first | {"trial": trial, "duration": duration}
    added, edited = _edited_and_added(
        _with_paragraphs(_EDIT_FIXATIONS, paragraphs),
        first,
        second,
        {"dwell", "block", "tr"},
        "fixations",
    )
    _same_dataset(added, edited, trial)


_WORD_TRIALS = ["tr", "item", ["subj", "item"]]


@given(
    was=st.sampled_from(_WORD_TRIALS),
    trial=st.sampled_from(_WORD_TRIALS),
    text=st.sampled_from(["word", "label"]),
    text_id=st.sampled_from([None, "item"]),
    paragraphs=st.booleans(),
)
def test_an_edited_words_mapping_gives_what_adding_with_it_gives(
    was, trial, text, text_id, paragraphs
):
    first = {
        "participant": "subj",
        "trial": was,
        "word_id": "ia",
        "text": "word",
        "x": "x",
        "y": "y",
        "width": "w",
        "height": "h",
    }
    second = first | {"trial": trial, "text": text}
    if text_id:
        second["text_id"] = text_id
    added, edited = _edited_and_added(
        _with_paragraphs(_EDIT_WORDS, paragraphs),
        first,
        second,
        {"item", "label", "tr"},
        "words",
    )
    _same_dataset(added, edited, trial)


@given(
    table=st.sampled_from([TableKind.WORDS, TableKind.FIXATIONS]),
    trial=st.sampled_from(_FIX_TRIALS + _WORD_TRIALS[1:]),
    swap=st.booleans(),
    text_id=st.sampled_from([None, "item", "block"]),
    paragraphs=st.booleans(),
)
def test_a_normalized_table_names_the_columns_it_read(
    table, trial, swap, text_id, paragraphs
):
    """Normalizing a table names where each of its columns came from: a field
    mapped to one column names that column, a composite Trial ID names each of
    its parts, and no name points at a column the file lacks. Every name is of
    a column the table holds, or of the unique ID that column also is, and the
    names read back unchanged from the form a saved dataset keeps them in."""
    if table is TableKind.WORDS:
        raw = _EDIT_WORDS.assign(block=_EDIT_WORDS["item"])
        schema = {
            "participant": "subj",
            "word_id": "ia",
            "text": "label" if swap else "word",
            "x": "x",
            "y": "y",
            "width": "w",
            "height": "h",
        }
    else:
        raw = _EDIT_FIXATIONS.assign(item=_EDIT_FIXATIONS["block"])
        schema = {
            "participant": "subj",
            "x": "fx",
            "y": "fy",
            "duration": "dwell" if swap else "dur",
        }
    schema["trial"] = trial
    if text_id:
        schema["text_id"] = text_id
    raw = _with_paragraphs(raw, paragraphs)
    frame, names = data.normalize(table, raw, schema)

    for field, column in schema.items():
        parts = tuple(column) if isinstance(column, list) else (column,)
        entry = names.source(_CANONICAL[field])
        assert entry is not None, field
        assert entry.sources == parts, field
        assert entry.kind == (COMPOSITE if len(parts) > 1 else MAPPED), field
    read = {e.kind for e in names.entries.values()} & {MAPPED, COMPOSITE, CONVERTED}
    assert read
    for column, entry in names.entries.items():
        if entry.kind in (MAPPED, COMPOSITE, CONVERTED):
            assert set(entry.sources) <= set(raw.columns), column
    assert set(names.entries) - set(frame.columns) <= {
        "unique_trial_id",
        "unique_text_id",
    }
    assert ColumnNames.from_payload(names.to_payload()) == names


_SETTING_SCALARS = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-3, 3),
    st.floats(allow_nan=False, width=16),
    st.text(max_size=3),
)
_SETTING_DICTS = st.dictionaries(
    st.one_of(st.integers(-3, 3), st.text(max_size=3)), _SETTING_SCALARS, max_size=3
)


@given(first=_SETTING_DICTS, other=_SETTING_DICTS, look_alike=st.booleans())
def test_different_figure_settings_never_share_a_cache_key(first, other, look_alike):
    """A figure cached for one setting is never shown for another: two inputs
    may differ in key while equal (an extra miss), never share one while not.
    Half the time the second setting is the first one written as text, the
    pair a key that stringifies would mix up."""
    from scanpath_studio.ui.tabs import _figure_input_key

    second = {str(k): str(v) for k, v in first.items()} if look_alike else other
    frame = pd.DataFrame({"x": [1.0]})
    if first != second:
        assert _figure_input_key(frame, frame, {"option": first}) != (
            _figure_input_key(frame, frame, {"option": second})
        )


# --- a replayed recipe keeps the readings the app keeps ------------------------

#: Three readers' readings of three texts, and a fourth reader (p4) the
#: fixations have and the words do not: a condition only the fixations carry
#: (`difficulty`), one only the words carry (`genre`), and a numeric
#: trial-level score one reading lacks.
_POOL_READINGS = [(p, t) for p in ("p1", "p2", "p3") for t in ("t1", "t2", "t3")]
_FIXATION_READINGS = [*_POOL_READINGS, ("p4", "t1")]
_POOL_FIXATIONS = pd.DataFrame(
    {
        "participant_id": [p for p, _ in _FIXATION_READINGS for _ in range(2)],
        "trial_id": [t for _, t in _FIXATION_READINGS for _ in range(2)],
        "difficulty": [
            "Adv" if (int(p[1]) + int(t[1])) % 2 else "Ele"
            for p, t in _FIXATION_READINGS
            for _ in range(2)
        ],
        "score": [
            np.nan if (p, t) == ("p3", "t2") else float(int(p[1]) * int(t[1]))
            for p, t in _FIXATION_READINGS
            for _ in range(2)
        ],
        "duration_ms": [200.0] * (2 * len(_FIXATION_READINGS)),
    }
)
_POOL_WORDS = pd.DataFrame(
    {
        "participant_id": [p for p, _ in _POOL_READINGS],
        "trial_id": [t for _, t in _POOL_READINGS],
        "word_id": [1] * len(_POOL_READINGS),
        "genre": ["news" if t == "t1" else "story" for _, t in _POOL_READINGS],
    }
)


@given(
    participants=st.none()
    | st.lists(st.sampled_from(["p1", "p2", "p3"]), unique=True, max_size=3),
    difficulty=st.none() | st.sets(st.sampled_from(["Adv", "Ele"]), min_size=1),
    genre=st.none() | st.sets(st.sampled_from(["news", "story"]), min_size=1),
    score=st.none() | st.tuples(st.integers(0, 9), st.integers(0, 9)).map(sorted),
    drop_unknown=st.booleans(),
)
def test_a_replayed_recipe_keeps_the_readings_the_app_keeps(
    participants, difficulty, genre, score, drop_unknown
):
    """A Corpus Analysis recipe names the pool's filters; `analyze` replays
    them with its own reading of the recipe. Both keep the same readings."""
    from scanpath_studio.analysis.analysis_recipe import _select_words

    metadata = {
        column: values
        for column, values in (("difficulty", difficulty), ("genre", genre))
        if values
    }
    ranges = {"score": (float(score[0]), float(score[1]))} if score else {}
    drop = ["score"] if score and drop_unknown else []
    kept = data.select_trials(
        _POOL_WORDS,
        _POOL_FIXATIONS,
        participants=participants,
        metadata=metadata,
        ranges=ranges,
        drop_unknown=drop,
    ).words
    selection = {
        "conditions": {column: sorted(values) for column, values in metadata.items()},
        "ranges": {column: list(bounds) for column, bounds in ranges.items()},
        "drop_unknown": drop,
        "word_fields": sorted(set(metadata) & {"genre"}),
        "fixation_fields": sorted((set(metadata) | set(ranges)) - {"genre"}),
    }
    if participants is not None:
        selection["participants"] = participants
    replayed = _select_words(
        _POOL_WORDS, _POOL_FIXATIONS, selection, metadata={}, annotations=None
    )
    assert data.trial_keys(replayed) == data.trial_keys(kept)


@given(
    participants=st.none()
    | st.lists(st.sampled_from(["p1", "p2", "p3"]), unique=True, max_size=3),
    difficulty=st.none() | st.sets(st.sampled_from(["Adv", "Ele"]), min_size=1),
    genre=st.none() | st.sets(st.sampled_from(["news", "story"]), min_size=1),
    score=st.none() | st.tuples(st.integers(0, 9), st.integers(0, 9)).map(sorted),
    drop_unknown=st.booleans(),
    readings=st.none() | st.sets(st.sampled_from(_POOL_READINGS)),
)
def test_the_filter_diagnosis_steps_together_keep_what_the_filters_keep(
    participants, difficulty, genre, score, drop_unknown, readings
):
    """The empty-pool report names each filter as a step of its own; applied
    one after another, the steps keep the pool the filters keep together."""
    from scanpath_studio.ui import app

    metadata = {
        column: values
        for column, values in (("difficulty", difficulty), ("genre", genre))
        if values
    }
    ranges = {"score": (float(score[0]), float(score[1]))} if score else {}
    drop = ["score"] if score and drop_unknown else []
    filters: list[Filter] = []
    if participants is not None:
        filters.append(Participants(tuple(participants), ("filter_participants",)))
    if score:
        low, high = ranges["score"]
        filters.append(
            Range("score", low, high, not drop_unknown, ("filter_score_range",))
        )
    filters.extend(
        Membership(column, frozenset(values), (f"filter_{column}",))
        for column, values in metadata.items()
    )
    if readings is not None:
        filters.append(
            Readings(frozenset(readings), ("trial",), ("filter_trialmeta_block",))
        )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(app.st, "session_state", {})
        steps = app._filter_diagnosis_steps(TrialFilters(tuple(filters)))
    # As the report applies them: each step on its own to the whole pool.
    pool = data.trial_keys(_POOL_WORDS) | data.trial_keys(_POOL_FIXATIONS)
    stepped = set(pool)
    for _label, apply, _keys in steps:
        words, fixations = apply(_POOL_WORDS, _POOL_FIXATIONS)
        stepped &= data.trial_keys(words) | data.trial_keys(fixations)
    kept = data.select_trials(
        _POOL_WORDS,
        _POOL_FIXATIONS,
        participants=participants,
        metadata=metadata,
        ranges=ranges,
        drop_unknown=drop,
    )
    kept_words, kept_fixations = kept.words, kept.fixations
    if readings is not None:
        kept_words, kept_fixations = data.filter_to_keys(
            kept_words, kept_fixations, readings
        )
    assert stepped == data.trial_keys(kept_words) | data.trial_keys(kept_fixations)


#: The filter pool's readings with their texts, and a participant, a trial and
#: a text metadata table over them, each with one categorical field.
_POOL_TEXTS = {"t1": "a", "t2": "a", "t3": "b"}
_TEXT_POOL = tuple(
    frame.assign(text_id=frame["trial_id"].map(_POOL_TEXTS))
    for frame in (_POOL_WORDS, _POOL_FIXATIONS)
)
_POOL_METADATA = {
    md.Grain.PARTICIPANT: pd.DataFrame(
        {
            "participant_id": ["p1", "p2", "p3", "p4"],
            "language": ["en", "he", "en", "de"],
        }
    ),
    md.Grain.TRIAL: pd.DataFrame(
        {"trial_id": ["t1", "t2", "t3"], "block": ["A", "B", "A"]}
    ),
    md.Grain.TEXT: pd.DataFrame({"text_id": ["a", "b"], "topic": ["x", "y"]}),
}
#: Each multiselect filter of that pool, by its widget key after ``filter_``,
#: with every value it offers.
_POOL_PICKS = {
    "participants": ["p1", "p2", "p3", "p4"],
    "text_id": ["a", "b"],
    "difficulty": ["Adv", "Ele"],
    "genre": ["news", "story"],
    "meta_language": ["de", "en", "he"],
    "trialmeta_block": ["A", "B"],
    "textmeta_topic": ["x", "y"],
}


@given(
    prefix=st.sampled_from(trial_filters_ui.FILTER_PREFIXES),
    widgets=st.fixed_dictionaries(
        {},
        optional={
            **{
                name: st.lists(st.sampled_from(values), unique=True)
                for name, values in _POOL_PICKS.items()
            },
            "score_range": st.tuples(st.integers(0, 9), st.integers(0, 9)).map(
                lambda pair: tuple(sorted(pair))
            ),
            "keepunknown_score_range": st.booleans(),
            "favorites": st.booleans(),
            "req_tags": st.lists(st.sampled_from(["good", "odd"]), unique=True),
            "exc_tags": st.lists(st.sampled_from(["bad", "odd"]), unique=True),
        },
    ),
)
def test_clearing_one_trial_filter_leaves_the_others_as_they_were(prefix, widgets):
    """Each filter carries the widget keys that set it, the metadata tables'
    included: a participant table's with the participant picker's, the trial
    and text tables' with the readings they keep. So clearing one filter (the
    empty-pool report's per-filter button) takes it out of the pool's filters
    and re-derives the others unchanged, in the same order."""
    readings = md.recording_keys(*_TEXT_POOL)
    session = {
        "wizard_filter_fields": ["difficulty", "genre", "score"],
        **{
            grain.session_key: grain.build(
                table, table.columns[0], keys=grain.loaded_keys(readings)
            )
            for grain, table in _POOL_METADATA.items()
        },
        **{f"{prefix}filter_{name}": value for name, value in widgets.items()},
    }

    def narrows(name):  # keeps some of the values it offers, not all
        return 0 < len(widgets.get(name) or ()) < len(_POOL_PICKS[name])

    # The score spans 1 to 9, and one reading has none.
    low, high = widgets.get("score_range", (1, 9))
    expected = {
        name: kind
        for kind, names in (
            ("Participants", ["participants", "meta_language"]),
            ("Membership", ["text_id", "difficulty", "genre"]),
            ("Readings", ["trialmeta_block", "textmeta_topic"]),
        )
        for name in names
        if narrows(name)
    }
    if narrows("meta_language"):
        expected["participants"] = "Participants"
    if low > 1 or high < 9 or widgets.get("keepunknown_score_range") is False:
        expected["score_range"] = "Range"
    for name in ("favorites", "req_tags", "exc_tags"):
        if widgets.get(name):
            expected[name] = "Annotation"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(trial_filters_ui.st, "session_state", dict(session))
        derived = trial_filters_ui._compute_trial_filters(
            *_TEXT_POOL, prefix=prefix, fields=session["wizard_filter_fields"]
        )
        assert {
            key.removeprefix(f"{prefix}filter_"): type(f).__name__
            for f in derived.filters
            for key in f.widget_keys
        } == expected
        for cleared in derived.filters:
            patch.setattr(trial_filters_ui.st, "session_state", dict(session))
            trial_filters_ui.clear_trial_filter(
                *cleared.widget_keys,
                prefix=prefix,
                frames=_TEXT_POOL,
                fields=session["wizard_filter_fields"],
            )
            after = trial_filters_ui.read_trial_filters(prefix)
            assert after.filters == tuple(f for f in derived.filters if f != cleared)


@given(
    participants=st.none()
    | st.lists(st.sampled_from(["p1", "p2", "p3", "p4"]), unique=True, max_size=4),
    difficulty=st.none() | st.sets(st.sampled_from(["Adv", "Ele"]), min_size=1),
    genre=st.none() | st.sets(st.sampled_from(["news", "story"]), min_size=1),
    score=st.none() | st.tuples(st.integers(0, 9), st.integers(0, 9)).map(sorted),
    added=st.sampled_from(["participants", "difficulty", "genre", "score"]),
)
def test_adding_a_trial_filter_never_widens_the_pool(
    participants, difficulty, genre, score, added
):
    """Each filter decides a reading on its own, so one more filter can only
    leave readings out — also when the readers picked have no Words rows (p4)
    and a condition only the Words carry is on."""

    def pool(with_added: bool):
        chosen = {
            "participants": participants,
            "difficulty": difficulty,
            "genre": genre,
            "score": score,
        }
        if not with_added:
            chosen[added] = None
        metadata = {
            column: chosen[column]
            for column in ("difficulty", "genre")
            if chosen[column]
        }
        ranges = (
            {"score": tuple(map(float, chosen["score"]))} if chosen["score"] else {}
        )
        kept = data.select_trials(
            _POOL_WORDS,
            _POOL_FIXATIONS,
            participants=chosen["participants"],
            metadata=metadata,
            ranges=ranges,
        )
        return data.trial_keys(kept.words) | data.trial_keys(kept.fixations)

    assert pool(with_added=True) <= pool(with_added=False)


_DATASET_NAME = st.text(min_size=1, max_size=80).filter(
    lambda name: (
        name.strip()
        and name.strip().casefold()
        not in {reserved.casefold() for reserved in RESERVED_SOURCE_NAMES}
    )
)


@settings(max_examples=40, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(
        _DATASET_NAME,
        min_size=1,
        max_size=4,
        unique_by=lambda name: name.strip().casefold(),
    )
)
def test_datasets_added_from_a_script_restore_under_their_names(names):
    """Every name a script adds a dataset under is the name the app's list
    shows after a restore, each with its own tables, whatever the text."""
    import tempfile
    from pathlib import Path

    from scanpath_studio.dataio import persistence
    from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for index, name in enumerate(names):
            payload = {
                "words": pd.DataFrame({"trial_id": ["t"], "word_id": [index]}),
                "fixations": pd.DataFrame(),
                "raw_gaze": pd.DataFrame(),
            }
            persistence.store_dataset(payload, name, root=root)
        session: dict = {}
        assert persistence.restore_state(session, root)
        aliases = session.get(DATASET_ALIASES_KEY) or {}
        shown = {
            aliases.get(token, token): int(entry["words"]["word_id"].iloc[0])
            for token, entry in session["_datasets"].items()
        }
        assert shown == {name.strip(): index for index, name in enumerate(names)}


@given(
    st.sets(st.sampled_from(controls.RAIL_SECTIONS)),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz._", max_size=30),
)
def test_folded_rail_sections_round_trip_through_their_cookie(folded, junk):
    value = controls.format_folded_sections(folded)
    assert controls.parse_folded_sections(value) == folded
    # Stray parts in a cookie never drop a section, nor name an unknown one.
    assert controls.parse_folded_sections(f"{junk}.{value}") >= folded
    assert controls.parse_folded_sections(junk) <= set(controls.RAIL_SECTIONS)


#: The readings of the small dataset the annotation properties write to:
#: whole trials, and screens of a multipart one.
_ANNOTATED_TRIALS = [("p_1", "t 1"), ("p_1", "07"), ("P2", "t 1")]
_ANNOTATED_SCREENS = [
    ("p_1", "t 1", "s1"),
    ("p_1", "t 1", "s2"),
    ("P2", "t 1", "page 2"),
]
_TAG = st.text(max_size=12)
#: Item ids the dataset below has on every screen.
_ITEM_IDS = [1, 2, 10, 11]


def _marks_of(id_column: str, **more: st.SearchStrategy) -> st.SearchStrategy:
    """What a file may say about a reading's fixations or words."""
    return st.lists(
        st.fixed_dictionaries(
            {
                id_column: st.sampled_from([*_ITEM_IDS, *map(str, _ITEM_IDS)]),
                "flagged": st.booleans(),
                "tags": st.lists(_TAG, max_size=3),
                **more,
            }
        ),
        max_size=4,
    )


_ANNOTATION_ENTRY = st.fixed_dictionaries(
    {
        "star": st.booleans(),
        "tags": st.lists(_TAG, max_size=4),
        "note": st.text(max_size=30),
        "fixations": _marks_of("fixation_id", eye=st.sampled_from(["L", "R", None])),
        "words": _marks_of("word_id"),
    }
)
_ANNOTATION_STORE = st.dictionaries(
    st.sampled_from(_ANNOTATED_TRIALS + _ANNOTATED_SCREENS),
    _ANNOTATION_ENTRY,
    max_size=5,
)


def _annotated_frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    """The words and fixations of a dataset with the readings above: each has
    the items of `_ITEM_IDS`, its fixations from both eyes."""
    screened = {screen[:2] for screen in _ANNOTATED_SCREENS}
    readings = [
        *((*trial, None) for trial in _ANNOTATED_TRIALS if trial not in screened),
        *_ANNOTATED_SCREENS,
    ]
    columns = ["participant_id", "trial_id", "screen_id"]
    words = pd.DataFrame(
        [(*r, i, "word") for r in readings for i in _ITEM_IDS],
        columns=[*columns, "word_id", "text"],
    )
    fixations = pd.DataFrame(
        [(*r, i, eye) for r in readings for i in _ITEM_IDS for eye in ("L", "R")],
        columns=[*columns, "fixation_id", "eye"],
    )
    return words, fixations


@contextmanager
def _script_cache():
    """The dataset above in a cache folder of its own, as a script sees it."""
    import os
    import tempfile
    from unittest import mock

    from scanpath_studio.dataio import persistence

    words, fixations = _annotated_frames()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        tables = {"words": words, "fixations": fixations}
        persistence.store_dataset(tables, "Data", root=root)
        env = {"SCANPATH_STUDIO_STATE_DIR": str(root), "SCANPATH_STUDIO_PERSIST": "1"}
        with mock.patch.dict(os.environ, env):
            yield root


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    _ANNOTATION_STORE,
    st.sampled_from(annotations_file.PARTS),
    st.sampled_from(["merge", "replace"]),
    st.booleans(),
)
def test_annotations_a_script_writes_read_back_as_written(raw, part, mode, as_csv):
    """Whatever a script writes — favorites, any tags, any note on trials and
    screens, flags and tags on their fixations and words — `read_annotations`
    gives back, normalized as the app normalizes an entry (tags trimmed,
    sorted and deduplicated). Any one table of it written back unchanged, as a
    DataFrame or as CSV text, changes nothing in any of them."""
    import scanpath_studio.api as sps
    import scanpath_studio.dataio.annotations as ann

    def read() -> dict[str, pd.DataFrame]:
        return {name: sps.read_annotations("Data", name) for name in ann.PARTS}

    with _script_cache():
        sps.write_annotations("Data", ann.store_to_records(raw))
        tables = read()
        expected = ann.records_to_store(ann.store_to_records(raw))
        trials = {k: e for k, e in expected.items() if ann.has_trial_part(e)}
        pd.testing.assert_frame_equal(
            tables[ann.TRIALS], ann.store_to_frame(trials, screens=True)
        )
        table = tables[part]
        if as_csv:
            # A CSV cell separates its tags with ";".
            assume(not any(";" in tag for tags in table["tags"] for tag in tags))
            table = ann.read_csv(io.BytesIO(ann.frame_csv(table).encode()))
        if table.empty:
            return
        result = sps.write_annotations("Data", table, mode=mode)
        assert result.unknown.empty and result.unknown_items.empty
        for name, after in read().items():
            pd.testing.assert_frame_equal(after, tables[name])


@settings(max_examples=40, suppress_health_check=[HealthCheck.too_slow])
@given(_ANNOTATION_STORE)
def test_an_app_export_imported_by_a_script_restores_in_the_app(raw):
    """The app's exported `annotations.json`, imported by `write_annotations`,
    is the store the next app session restores for that dataset, and importing
    it in the app gives the same."""
    import scanpath_studio.api as sps
    import scanpath_studio.dataio.annotations as ann
    from scanpath_studio.dataio import persistence

    store = ann.records_to_store(ann.store_to_records(raw))
    exported = ann.serialize(store, dataset="Data")
    assert ann.deserialize(exported) == store
    with _script_cache() as root:
        sps.write_annotations("Data", json.loads(exported))
        session: dict = {}
        assert persistence.restore_state(session, root)
        held = ann.store_for(session, "Data")
        words, fixations = _annotated_frames()
        units, _ = ann.dataset_units(
            store, _ANNOTATED_TRIALS, words=words, fixations=fixations
        )
        imported: dict = {}
        ann.write_units(imported, units)
        assert imported == held
        # Exported again and imported, it is the same store.
        again = ann.deserialize(ann.serialize(held, dataset="Data"))
        assert again == held


def _linkable_values() -> dict[str, list]:
    """Each option a link carries, at its API default and at another value."""
    from scanpath_studio import api
    from scanpath_studio.figures import view_links
    from tests.test_render_every_option import NON_DEFAULT

    # The player's and the window's, which are no figure options.
    extra_defaults = {
        "playback_speed": 1.0,
        "autoplay": True,
        "illustration_label": "auto",
        "fixation_index_range": None,
    }
    defaults = {
        **api.figure_options("static"),
        **api.figure_options("animation"),
        **extra_defaults,
    }
    other = {
        **NON_DEFAULT,
        "palette": "Print / grayscale",
        "playback_speed": 2.0,
        "autoplay": False,
        "illustration_label": "show",
        "fixation_index_range": (2, 9),
    }
    return {
        name: [defaults.get(name, other[name]), other[name]]
        for name in sorted(view_links.LINKED_OPTIONS)
    }


_LINK_TEXT = st.text(min_size=1, max_size=20).filter(lambda s: s == s.strip())
#: The local keys of the recipient's two datasets in the link round trip.
_RECIPIENT_KEYS = ("their key", "another")


@settings(max_examples=60, suppress_health_check=[HealthCheck.too_slow])
@given(
    name=_LINK_TEXT,
    participant=st.one_of(st.none(), _LINK_TEXT),
    trial=st.one_of(st.none(), _LINK_TEXT),
    screen=st.one_of(st.none(), _LINK_TEXT),
    data=st.data(),
)
def test_a_script_link_opens_its_dataset_reading_and_settings(
    name, participant, trial, screen, data
):
    """`api.app_link`, read by the app: the dataset it names is the one opened,
    the reading is the one it names, and every setting it carries lands in the
    session keys the rail draws from."""
    from urllib.parse import urlsplit

    from scanpath_studio import api
    from scanpath_studio.figures import view_links
    from scanpath_studio.figures.code_snippet import _comparable
    from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

    # A name the app ships or downloads itself (the bundled demo, a public
    # corpus) links to that source instead, as Share writes it.
    assume(view_links.builtin_source_params(name) is None)
    # The recipient below keeps a dataset under each of these local keys, and
    # a link's name is matched against local keys before shown names.
    assume(name not in _RECIPIENT_KEYS)
    values = _linkable_values()
    chosen = data.draw(st.sets(st.sampled_from(sorted(values)), max_size=12))
    options = {key: data.draw(st.sampled_from(values[key])) for key in chosen}
    if trial is None:
        screen = None
    with pytest.MonkeyPatch.context() as patch:
        # Nothing saved: the link names the dataset alone, never from the
        # user's own saved work.
        patch.setenv("SCANPATH_STUDIO_STATE_DIR", "/nonexistent/scanpath-studio")
        url = api.app_link(
            name, participant, trial, screen=screen, port=8765, **options
        )
    parts = urlsplit(url)
    assert (parts.scheme, parts.netloc, parts.path) == ("http", "localhost:8765", "/")
    query = dict(parse_qsl(parts.query, keep_blank_values=True))

    recipient = {
        "_datasets": {key: {} for key in _RECIPIENT_KEYS},
        DATASET_ALIASES_KEY: {"their key": name, "another": name + " (2)"},
    }
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(url_state.st, "session_state", recipient)
        patch.setattr(url_state.st, "query_params", query)
        assert url_state.resolve_link_dataset((), None) == "their key"
        url_state.apply_url_preset()
    assert query.get("participant") == participant
    assert query.get("trial_id") == trial
    assert query.get("screen") == screen
    if participant is not None:
        assert recipient["single_participant"] == participant
    expected = view_links.options_state(
        {**options, "palette": api.resolve_palette(options["palette"])}
        if "palette" in options
        else options
    )
    for key, value in expected.items():
        assert key in recipient, key
        assert _comparable(recipient[key]) == _comparable(value), key


# ---------------------------------------------------------------------------
# A text table read past the `#` lines above its header
# ---------------------------------------------------------------------------
@settings(max_examples=200)
@given(
    above=st.binary(max_size=20),
    rest=st.binary(max_size=60),
    mark=st.sampled_from([b"", b"\xef\xbb\xbf"]),
    steps=st.lists(
        st.tuples(st.sampled_from(["seek", "read"]), st.integers(0, 70)), max_size=12
    ),
)
def test_a_stream_past_a_preamble_reads_as_the_bytes_after_it(above, rest, mark, steps):
    """Whatever is read and sought, and wherever else the upload's own
    position is moved meanwhile."""
    upload = io.BytesIO(mark + above + rest)
    past = data._TextReader(data._PastPreamble(upload, len(mark + above), mark))
    plain = io.BytesIO(mark + rest)
    for step, n in steps:
        upload.seek(n)
        if step == "seek":
            assert past.seek(n) == plain.seek(n)
        else:
            assert past.read(n) == plain.read(n)
    assert past.seek(0, io.SEEK_END) == plain.seek(0, io.SEEK_END)
    past.close()
    assert not upload.closed
    assert upload.tell() == 0


# ---------------------------------------------------------------------------
# The sample data's name in a saved settings file
# ---------------------------------------------------------------------------
def _any_case(name: str) -> st.SearchStrategy[str]:
    return st.lists(st.booleans(), min_size=len(name), max_size=len(name)).map(
        lambda upper: "".join(
            c.upper() if u else c.lower() for c, u in zip(name, upper, strict=True)
        )
    )


def _sample_data_names() -> st.SearchStrategy[str]:
    """Every name a settings file can carry for the sample data: its token, as
    files saved under that shown name hold it, and the name the app shows now,
    in any case."""
    from scanpath_studio.shared.constants import DEMO_CHOICE
    from scanpath_studio.ui import dataset_registry

    return st.sampled_from(
        [DEMO_CHOICE, dataset_registry.picker_name_for(DEMO_CHOICE)]
    ).flatmap(_any_case)


@settings(max_examples=40, suppress_health_check=[HealthCheck.too_slow])
@given(
    name=st.one_of(_sample_data_names(), st.text(max_size=20)),
    padded=st.booleans(),
    yours=st.booleans(),
)
@example(name="sample data", padded=False, yours=True)
@example(name="Sample data", padded=False, yours=False)
@example(name="Bundled demo", padded=False, yours=True)
@example(name="Bundled demo", padded=True, yours=False)
def test_a_settings_file_from_the_sample_data_reads_back_as_the_sample_data(
    name, padded, yours
):
    """A settings file written on the sample data, under the name the app
    showed then or shows now, is read back as the sample data: `read_view`
    opens its reading's paragraph and names it as the app does now,
    ``render --settings`` loads ``--sample`` without being told, and an export
    of it cites OneStop. Any other name is left as the dataset it names, and
    so is the sample data's name when a dataset saved on this computer is
    listed under it (``yours``): one saved before the name was reserved."""
    import os
    import tempfile
    from unittest import mock

    from scanpath_studio import cli
    from scanpath_studio.figures import plot_config
    from scanpath_studio.figures.export import _bundle_corpus
    from scanpath_studio.figures.saved_view import read_view
    from scanpath_studio.figures.view_request import ViewRequest
    from scanpath_studio.shared.constants import (
        BUILTIN_SHOWN_NAMES,
        DEMO_CHOICE,
        SAMPLE_DATA_NAME,
    )
    from scanpath_studio.shared.documents import envelope

    saved = f"  {name} " if padded else name
    sample = not yours and name.strip().casefold() in {
        DEMO_CHOICE.casefold(),
        BUILTIN_SHOWN_NAMES[DEMO_CHOICE].casefold(),
    }
    config = plot_config.build_plot_config(
        ViewRequest(
            mode=Mode.STATIC,
            participant="l37_273",
            trial="l37_273_2_2_2_Adv",
            canvas=(2560, 1440),
            base_font_size=16,
            settings={},
        ),
        viz_settings={},
        gaze_points=0,
        data_source=saved,
        app_version="test",
        exported_at="now",
        state={},
    )
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "cache"
        if yours:
            root.mkdir()
            stored = {"datasets": {name.strip(): {}}, "session": {}}
            (root / "manifest.json").write_text(
                json.dumps(envelope(persistence.RECOVERY_CACHE, stored)),
                encoding="utf-8",
            )
        path = Path(folder) / "settings.json"
        path.write_text(json.dumps(config), encoding="utf-8")
        with mock.patch.dict(os.environ, {persistence.STATE_DIR_ENV_VAR: str(root)}):
            view = read_view(config)
            args, _ = cli._saved_render_args(
                cli._render_parser(), ["--settings", str(path), "-o", "x.html"]
            )
            # No other name this short is a corpus' label.
            assert (_bundle_corpus({}, saved) == "onestop") is sample
            # The app's export says whose dataset it holds.
            app_settings = {"data_source": name.strip(), "data_source_own": yours}
            assert not (yours and _bundle_corpus(app_settings, ""))
    assert view.sample is sample
    assert view.dataset_name == (SAMPLE_DATA_NAME if sample else saved)
    assert view.screen == ("Paragraph" if sample else None)
    assert args.sample is sample


# ---------------------------------------------------------------------------
# The Comparisons subtab's Match field on a link (`?match=`)
# ---------------------------------------------------------------------------
_MATCH_NAME = st.one_of(
    st.sampled_from(["same_text", "same_participant", "@same_text", "text_id"]),
    st.text(min_size=1, max_size=12),
)


@settings(max_examples=200)
@given(
    columns=st.lists(_MATCH_NAME, max_size=6, unique=True),
    sentinels=st.booleans(),
    renamed=st.dictionaries(_MATCH_NAME, _MATCH_NAME, max_size=6),
    data=st.data(),
)
def test_a_match_field_a_link_writes_reads_back_as_itself(
    columns, sentinels, renamed, data
):
    """Whatever the dataset calls its columns — a friendly spelling, a raw
    ``@…`` choice, another option's name — the spelling Share writes for a
    Match option reads back as that option, and only a value that names an
    option is accepted."""
    from scanpath_studio.dataio.column_names import ColumnNames, SourceName
    from scanpath_studio.ui.comparisons_tab import match_from_link, match_link_value

    options = (["@same_text", "@same_participant"] if sentinels else []) + [
        c for c in columns if c not in ("@same_text", "@same_participant")
    ]
    assume(options)
    names = ColumnNames(
        {
            column: SourceName((source,))
            for column, source in renamed.items()
            if column in options
        }
    )
    choice = data.draw(st.sampled_from(options))
    spelled = match_link_value(choice, options, names)
    assert match_from_link(spelled, options, names) == choice
    # A column keeps the dataset's own name unless that name is taken.
    if choice not in ("@same_text", "@same_participant"):
        assert spelled in (choice, names.display(choice))
    value = data.draw(_MATCH_NAME)
    assert match_from_link(value, options, names) in (None, *options)


#: Ids that join into one another: few characters, the labels' separator too.
_READING_ID = st.lists(st.sampled_from(["p", "1", " · ", "2"]), max_size=3).map(
    lambda parts: "x" + "".join(parts)
)


@settings(max_examples=150)
@given(
    choice=st.sampled_from(["@same_text", "@same_participant", "condition"]),
    readings=st.lists(
        st.tuples(_READING_ID, _READING_ID, st.sampled_from("AB")),
        min_size=2,
        max_size=6,
        unique_by=lambda reading: reading[:2],
    ),
)
def test_every_reading_on_a_comparisons_page_has_its_own_name(choice, readings):
    """The selected trial and its matches are never named alike, whichever of
    them share a participant, a trial id or a text."""
    from scanpath_studio.ui.comparisons_tab import (
        SelectedReading,
        _panel_captions,
        _reading_labels,
    )

    frames = {
        (pid, trial): pd.DataFrame(
            {"participant_id": [pid], "trial_id": [trial], "text_id": [text]}
        )
        for pid, trial, text in readings
    }
    (key, own), *matches = frames.items()
    captions = _panel_captions(
        choice,
        dict(matches),
        "text_id",
        _reading_labels(frames),
        SelectedReading(*key, pd.DataFrame(), own),
    )
    assert set(captions) == set(frames)
    assert len(set(captions.values())) == len(frames)
    marked = [name for name in captions.values() if name.endswith(" (selected)")]
    assert marked == [captions[key]]


@settings(max_examples=60)
@given(match=_LINK_TEXT)
def test_a_script_link_s_match_waits_for_the_comparisons_subtab(match):
    """`api.app_link(match=…)` carries the value verbatim, and the reader parks
    it, unread, for the Comparisons subtab to check against its options."""
    from urllib.parse import urlsplit

    from scanpath_studio import api
    from scanpath_studio.shared.session_keys import MATCH_LINK_STATE_KEY

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SCANPATH_STUDIO_STATE_DIR", "/nonexistent/scanpath-studio")
        url = api.app_link("Pilot", match=match)
    query = dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))
    assert query["match"] == match
    recipient: dict = {}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(url_state.st, "session_state", recipient)
        patch.setattr(url_state.st, "query_params", query)
        url_state.apply_url_preset()
        url_state.apply_url_preset()
    assert recipient[MATCH_LINK_STATE_KEY] == {"value": match}


@given(
    onset=st.floats(0, 1e5, allow_nan=False),
    duration=st.floats(1e-3, 1e4, allow_nan=False),
    earlier=st.floats(0, 2e4, allow_nan=False),
    later=st.floats(0, 2e4, allow_nan=False),
    start=st.floats(*figure_fields.bounds("grow_start")),
)
def test_a_growing_fixation_never_shrinks_and_stays_in_its_bounds(
    onset, duration, earlier, later, start
):
    """The replay's current fixation grows monotonically from its start size
    to its full size, and is full once its duration has passed."""
    from scanpath_studio.figures import replay_frames

    run = {"times": [onset], "durations": [duration], "grow_start": start}
    first, second = sorted((earlier, later))
    a = replay_frames.growth(run, 0, onset + first)
    b = replay_frames.growth(run, 0, onset + second)
    assert start <= a <= b <= 1.0
    assert replay_frames.growth(run, 0, onset + duration) == pytest.approx(1.0)


_ENDS = st.floats(-1e7, 1e7, allow_nan=False)


@given(name=st.sampled_from(["x_range", "y_range"]), a=_ENDS, b=_ENDS)
def test_an_axis_range_reads_as_a_sorted_pair_and_reads_again_the_same(name, a, b):
    """Any two different numbers are an axis range, low to high in either
    order; reading the result again changes nothing. Equal ends are refused."""
    if a == b:
        with pytest.raises(ValueError, match=name):
            figure_fields.parse(name, (a, b))
        return
    read = figure_fields.parse(name, (a, b))
    assert read == (min(a, b), max(a, b))
    assert figure_fields.parse(name, read) == read
    assert figure_fields.parse(name, [b, a]) == read


@given(
    count=st.integers(1, 30),
    trail=st.integers(0, 40),
    time_ms=st.floats(-10, 400, allow_nan=False),
)
def test_a_replay_trail_shows_the_current_fixation_and_at_most_its_length_before(
    count, trail, time_ms
):
    """Each frame of a trail shows a run of consecutive fixations ending at the
    current one, at most ``trail`` + 1 long, and the saccades between them."""
    from scanpath_studio.figures import replay_frames

    xs = [float(i) for i in range(count)]
    terminal = {
        "traces": [0, 1],
        "data": [
            {"x": xs, "y": xs},
            {
                "x": [v for i in range(count - 1) for v in (xs[i], xs[i + 1], None)],
                "y": [v for i in range(count - 1) for v in (xs[i], xs[i + 1], None)],
            },
        ],
    }
    run = {
        "times": [10.0 * i for i in range(count)],
        "points": [0],
        "saccades": 1,
        "arrows": None,
        "current": None,
        "trail_length": trail,
    }
    frame = replay_frames.at_time(terminal, [run], time_ms, "f")
    shown = [i for i, x in enumerate(frame["data"][0]["x"]) if x is not None]
    reached = sum(t <= time_ms for t in run["times"])
    expected = list(range(max(0, reached - 1 - trail), reached))
    assert shown == expected
    lines = [x for x in frame["data"][1]["x"] if x is not None]
    assert len(lines) == 2 * max(0, len(expected) - 1)


@given(
    rows=st.lists(
        st.tuples(st.integers(0, 500), st.integers(0, 2000), st.booleans()),
        min_size=1,
        max_size=12,
    ),
    gap=st.integers(*map(int, figure_fields.bounds("fixation_gap_ms"))),
)
def test_a_reading_clock_keeps_recorded_onsets_and_runs_forward(rows, gap):
    """Estimating the missing onsets never moves a recorded one, and no
    fixation starts before the one it follows."""
    from scanpath_studio.analysis import measures
    from scanpath_studio.dataio import data

    durations, steps, known = map(list, zip(*rows))
    stamps = np.cumsum(steps).astype(float)
    known = np.array(known)
    frame = pd.DataFrame(
        {
            "duration_ms": np.array(durations, dtype=float),
            "timestamp_ms": np.where(known, stamps, np.nan),
            data.TIMESTAMP_SYNTHESIZED: ~known,
        }
    )
    clock = measures.reading_clock(frame, fixation_gap_ms=gap)
    assert clock.onsets[0] == 0
    assert (np.diff(clock.onsets) >= -1e-6).all()
    assert (clock.start_ms is None) == (not known.any())
    if clock.start_ms is not None:
        np.testing.assert_allclose(
            clock.onsets[known] + clock.start_ms, stamps[known], atol=1e-6
        )


_CHOICES = [f for f in figure_fields.FIELDS if isinstance(f, figure_fields.Choice)]
_BOUNDED = [
    f
    for f in figure_fields.FIELDS
    if isinstance(f, figure_fields.Number) and f.bounds is not None
]


@st.composite
def _choice_spelling(draw):
    """A choice option and any spelling of one of its values or aliases: the
    case of each letter and the separators between words are the writer's."""
    option = draw(st.sampled_from(_CHOICES))
    value = draw(st.sampled_from([*option.values, *option.aliases]))
    cased = "".join(ch.upper() if draw(st.booleans()) else ch.lower() for ch in value)
    sep = draw(st.sampled_from([" ", "-", "_", ""]))
    return option, value, cased.replace(" ", sep)


@given(_choice_spelling())
def test_a_choice_reads_in_any_spelling_and_reading_it_again_changes_nothing(case):
    option, value, spelling = case
    read = figure_fields.parse(option.name, spelling)
    assert read in option.values
    assert read == (value if value in option.values else option.aliases[value])
    assert figure_fields.parse(option.name, read) == read


@given(st.data())
def test_a_bounded_number_is_kept_inside_its_range_and_refused_outside(data):
    option = data.draw(st.sampled_from(_BOUNDED))
    lo, hi = option.bounds
    inside = data.draw(st.floats(lo, hi, allow_nan=False))
    assert figure_fields.parse(option.name, inside) == inside
    assert figure_fields.parse(option.name, str(inside)) == inside
    outside = data.draw(
        st.floats(allow_nan=False, allow_infinity=False).filter(
            lambda x: not lo <= x <= hi
        )
    )
    with pytest.raises(ValueError, match=option.name):
        figure_fields.parse(option.name, outside)


@given(st.data())
def test_built_figure_settings_read_again_are_the_same_settings(data):
    """Any spelling of choices and any in-range numbers, built into
    `FigureSettings`, are read once: building again from its own values
    gives the same settings."""
    from dataclasses import asdict

    from scanpath_studio.figures.figure_fields import FigureSettings

    drawn: dict[str, object] = {}
    for option, _value, spelling in data.draw(st.lists(_choice_spelling(), max_size=6)):
        drawn[option.name] = spelling
    for option in data.draw(st.lists(st.sampled_from(_BOUNDED), max_size=6)):
        lo, hi = option.bounds
        drawn[option.name] = data.draw(
            st.integers(math.ceil(lo), math.floor(hi))
            if option.integer
            else st.floats(lo, hi, allow_nan=False)
        )
    built = FigureSettings(
        canvas_width=200, canvas_height=100, base_font_size=16, **drawn
    )
    assert built.with_overrides(**asdict(built)) == built


@functools.cache
def _render_parser():
    from scanpath_studio import cli

    return cli._render_parser()


def _generated_flag_value(name: str) -> st.SearchStrategy:
    """A value of the option ``name``, one of those whose flag is generated."""
    option = figure_fields.BY_NAME[name]
    if name.endswith("_colorscale"):
        return st.sampled_from(["Viridis", "Greens", "Blues_r"])
    if isinstance(option, figure_fields.Choice):
        return st.sampled_from(option.values)
    if isinstance(option, figure_fields.Number) and option.bounds is not None:
        if option.integer:
            lo, hi = option.bounds
            return st.integers(int(lo), int(hi))
        return st.floats(*option.bounds)
    whole = getattr(option, "integer", False)
    number = st.integers(-500, 500) if whole else st.floats(0, 1e4)
    return {
        figure_fields.Switch: st.booleans(),
        figure_fields.Number: number,
        figure_fields.Pair: st.tuples(number, number),
        figure_fields.Color: st.from_regex(r"#[0-9a-f]{6}", fullmatch=True),
    }.get(
        type(option),
        st.from_regex(r"[A-Za-z_][A-Za-z0-9_ ·]{0,15}", fullmatch=True),
    )


@given(st.data())
def test_a_generated_flag_hands_the_builder_the_value_its_command_was_written_from(
    data,
):
    """For each option whose `render` flag and 🔗 Share → Code emitter are
    generated from `figure_fields`: the flags the emitter writes for a value,
    parsed by `render` and handed on, are that value."""
    from scanpath_studio import cli
    from scanpath_studio.figures import code_snippet as cs

    name = data.draw(st.sampled_from(cs.FIELD_FLAGS))
    value = data.draw(_generated_flag_value(name))
    argv = cs._CLI_EMITTERS[name](value)
    args = _render_parser().parse_args(argv)
    replay_only = figure_fields.BY_NAME[name].views <= figure_fields.REPLAY
    handed = cli._field_flag_values(args, replay_only=replay_only)
    if argv:
        assert handed == {name: value}
        got = handed[name]
        pairs = zip(got, value) if isinstance(value, tuple) else [(got, value)]
        assert all(type(a) is type(b) for a, b in pairs), (got, value)
    else:
        assert handed == {}
        assert value == figure_fields.default(name)


@functools.cache
def _demo_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
    from scanpath_studio import api

    corpus = api.load_sample_data(names="canonical")
    return corpus.words, corpus.fixations


@st.composite
def _demo_readings(draw):
    """Some of the demo's readings, as a reader's files might hand them over:
    fixations dropped, times rounded so two fixations share one, rows in any
    order and indexed in any order."""
    words, fixations = _demo_tables()
    reading = pd.MultiIndex.from_frame(fixations[["participant_id", "trial_id"]])
    chosen = draw(
        st.lists(
            st.sampled_from(sorted(reading.unique())),
            min_size=1,
            max_size=2,
            unique=True,
        )
    )
    fix = fixations.loc[reading.isin(chosen)].copy()
    rng = np.random.default_rng(draw(st.integers(0, 2**32 - 1)))
    fix = fix.loc[rng.random(len(fix)) >= draw(st.sampled_from([0.0, 0.2]))]
    tick = draw(st.sampled_from([None, 50.0, 400.0]))
    if tick is not None:
        fix["timestamp_ms"] = (fix["timestamp_ms"] // tick) * tick
    fix = fix.iloc[rng.permutation(len(fix))]
    if draw(st.booleans()):
        fix = fix.reset_index(drop=True)
    word_reading = pd.MultiIndex.from_frame(words[["participant_id", "trial_id"]])
    return words.loc[word_reading.isin(chosen)], fix


@settings(max_examples=30, suppress_health_check=[HealthCheck.too_slow])
@given(_demo_readings())
def test_runs_said_to_renumber_alike_do(readings):
    """A frame `_runs_renumber_alike` passes is numbered again exactly as it
    was, so `sentence_measures` may read its runs as they stand; a frame never
    numbered never passes."""
    from scanpath_studio.analysis.preprocessing import _runs_renumber_alike

    words, fixations = readings
    assigned = measures.assign_fixations_to_words(fixations, words)
    assert not _runs_renumber_alike(assigned)
    numbered = measures.materialize_runs(assigned)
    for column in measures.RUN_COLUMNS:
        assert not _runs_renumber_alike(numbered.drop(columns=column))
    assume(_runs_renumber_alike(numbered))
    pd.testing.assert_frame_equal(measures.materialize_runs(numbered), numbered)


@settings(max_examples=12, suppress_health_check=[HealthCheck.too_slow])
@given(_demo_readings())
def test_tables_built_from_shared_steps_match_tables_built_afresh(readings):
    """The analysis tables `aggregation.derived_tables` builds from one trial
    summary and from the runs `measures.enrich_fixations` numbered are the
    tables each would compute for itself."""
    from scanpath_studio.analysis.aggregation import (
        reader_summary_table,
        summary_inputs,
        trial_summary_table,
    )
    from scanpath_studio.analysis.preprocessing import sentence_measures

    words, enriched = summary_inputs(*readings)
    pd.testing.assert_frame_equal(
        sentence_measures(words, enriched, runs_numbered=True),
        sentence_measures(words, enriched),
    )
    pd.testing.assert_frame_equal(
        reader_summary_table(
            words, enriched, trial_summary=trial_summary_table(words, enriched)
        ),
        reader_summary_table(words, enriched),
    )


# ---------------------------------------------------------------------------
# The column-mapping fields and reading measures (`data_fields`)
# ---------------------------------------------------------------------------


def test_a_table_kind_is_written_as_its_name():
    """Wherever a table's name is written — a saved schema, a link, a CLI
    message, JSON — a `TableKind` reads as the string it always was."""
    for kind in TableKind:
        assert f"{kind}" == str(kind) == kind.value
        assert json.dumps({kind: [kind]}) == json.dumps({kind.value: [kind.value]})
        assert TableKind(kind.value) is kind


def test_the_mapping_form_asks_for_every_field_once():
    """Each table's form rows, with the word box's edges, are the fields not
    left off the form, each once and under its own name; and a schema key holds
    the same kind of value in every table, so one preview and one number check
    serve them all."""
    specs = {
        TableKind.WORDS: mapping_ui.WORD_FIELD_SPECS,
        TableKind.FIXATIONS: mapping_ui.FIX_FIELD_SPECS,
        TableKind.RAW_GAZE: mapping_ui.RAW_GAZE_FIELD_SPECS,
    }
    edges = [pair for pairs in mapping_ui._BOX_SUBFIELDS.values() for pair in pairs]
    for table, rows in specs.items():
        asked = [(s["key"], s["label"]) for s in rows if s["key"] != BOX_ROW]
        if table is TableKind.WORDS:
            asked += edges
        fields = [(f.key, f.label) for f in FIELDS[table] if f.place is not Place.OFF]
        assert sorted(asked) == sorted(fields), table
        assert len(set(asked)) == len(asked), table
    for key in {f.key for fields in FIELDS.values() for f in fields}:
        kinds = {f.value for fields in FIELDS.values() for f in fields if f.key == key}
        assert len(kinds) == 1, key


_MAPPED_TO = st.one_of(st.none(), st.just(""), st.text(min_size=1, max_size=5))


@given(table=st.sampled_from(list(TableKind)), pick=st.data())
def test_a_mapping_is_blocked_by_exactly_what_it_lacks(table, pick):
    """Words need a trial, a word ID and one whole box; fixations a trial, and
    X and Y or a word ID; raw gaze a trial, X and Y. Each blocker
    names only controls still unmapped."""
    keys = [f.key for f in FIELDS[table]]
    schema = pick.draw(st.dictionaries(st.sampled_from(keys), _MAPPED_TO))
    have = {key for key, column in schema.items() if column}
    required = {
        TableKind.WORDS: (("trial", "Trial ID"), ("word_id", "Word ID")),
        TableKind.FIXATIONS: (("trial", "Trial ID"),),
        TableKind.RAW_GAZE: (("trial", "Trial ID"), ("x", "X"), ("y", "Y")),
    }[table]
    expected = [f"missing {name}" for key, name in required if key not in have]
    origin, edges = {"x", "y", "width", "height"}, {"left", "right", "top", "bottom"}
    if table is TableKind.WORDS and not (origin <= have or edges <= have):
        expected.append("missing Word box (its edges, or x/y with width and height)")
    if table is TableKind.FIXATIONS and not ({"x", "y"} <= have or "word_id" in have):
        expected.append(
            "missing X and Y, or a Word ID to place each fixation at its word's center"
        )
    blockers = data.mapping_blockers(table.value, schema)
    assert [b.message for b in blockers] == expected
    for blocker in blockers:
        assert blocker.fields
        assert set(blocker.fields) <= set(keys) - have


_SPELLINGS = (str, str.upper, str.lower, lambda name: name.replace("_", " "))


@given(table=st.sampled_from(list(TableKind)), pick=st.data())
def test_a_column_named_like_a_candidate_is_proposed_for_its_field(table, pick):
    """A column carrying any name a field's auto-detection tries,
    in any case and with spaces for underscores, has that column proposed for
    the field."""
    field = pick.draw(st.sampled_from([f for f in FIELDS[table] if f.candidates]))
    name = pick.draw(st.sampled_from(field.candidates))
    spelled = pick.draw(st.sampled_from(_SPELLINGS))(name)
    frame = pd.DataFrame(columns=[spelled])
    if field.key == "word_order":
        # A saved order is restored only alongside the original Word IDs.
        assert data.propose_table_schema(frame, table)[field.key] is None
        frame[WORD_KEY] = []
    assert data.propose_table_schema(frame, table)[field.key] == spelled


@settings(max_examples=40)
@given(pick=st.data())
def test_a_brought_measure_keeps_its_values_under_its_own_column(pick):
    """A reading measure in a words table, under EyeLink's name or the app's
    own, is found and loaded under its canonical column with its values (a 0/1
    flag as a flag), and no measure the table lacks appears."""
    chosen = pick.draw(
        st.lists(st.sampled_from(BROUGHT_MEASURES), unique_by=lambda m: m.key)
    )
    words = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "IA_ID": [1, 2, 3],
            "IA_LABEL": ["a", "b", "c"],
            "IA_LEFT": [0, 10, 20],
            "IA_RIGHT": [10, 20, 30],
            "IA_TOP": [0, 0, 0],
            "IA_BOTTOM": [10, 10, 10],
        }
    )
    wrote = {}
    for measure in chosen:
        name = pick.draw(st.sampled_from((measure.candidates[0], measure.column)))
        cells = st.sampled_from([0, 1]) if measure.is_rate else st.integers(1, 500)
        wrote[measure.column] = pick.draw(st.lists(cells, min_size=3, max_size=3))
        words[name] = wrote[measure.column]
    out = data.normalize(TableKind.WORDS, words, data.propose_word_schema(words)).frame
    for measure in BROUGHT_MEASURES:
        if measure.column in wrote:
            read = out[measure.column].astype(float).tolist()
            assert read == [float(v) for v in wrote[measure.column]], measure.key
            if measure.is_rate:
                assert out[measure.column].dtype == "boolean", measure.key
        else:
            assert measure.column not in out.columns, measure.key


_MAYBE_COUNTS = st.none() | st.lists(
    st.none() | st.integers(0, 3), min_size=3, max_size=3
)


@given(counts=_MAYBE_COUNTS, totals=_MAYBE_COUNTS)
def test_total_skip_says_what_the_brought_measures_say(counts, totals):
    """A word is a total skip exactly when its fixation count is 0, or its
    total fixation duration where it has no count; missing where it has
    neither, and no column for a table with neither measure."""
    words = pd.DataFrame(
        {
            "participant_id": ["p1"] * 3,
            "trial_id": ["t1"] * 3,
            "IA_ID": [1, 2, 3],
            "IA_LABEL": ["a", "b", "c"],
            "IA_LEFT": [0, 10, 20],
            "IA_RIGHT": [10, 20, 30],
            "IA_TOP": [0, 0, 0],
            "IA_BOTTOM": [10, 10, 10],
        }
    )
    brought = {"IA_FIXATION_COUNT": counts, "IA_DWELL_TIME": totals}
    for column, values in brought.items():
        if values is not None:
            words[column] = pd.Series(values, dtype="float64")
    out = data.normalize(TableKind.WORDS, words, data.propose_word_schema(words)).frame
    if counts is None and totals is None:
        assert TOTAL_SKIP not in out.columns
        return
    blank = [None] * 3
    for flag, count, total in zip(
        out[TOTAL_SKIP], counts or blank, totals or blank, strict=True
    ):
        value = total if count is None else count
        assert (pd.isna(flag)) if value is None else (flag == (value == 0))


# ---------------------------------------------------------------------------
# An export bundle's scope only ever narrows its trials
# ---------------------------------------------------------------------------
_SCOPE_IDS = st.sampled_from(["p1", "p2", "1", "01", "t1", "t2", ""])


@st.composite
def _bundle_trials(draw):
    """A bundle's trial list: one row per reading, some ids digits that
    differ only by a leading zero, the text column sometimes missing a value."""
    rows = draw(
        st.lists(
            st.tuples(_SCOPE_IDS, _SCOPE_IDS, st.one_of(st.none(), _SCOPE_IDS)),
            max_size=8,
            unique_by=lambda row: row[:2],
        )
    )
    return pd.DataFrame(rows, columns=["participant_id", "trial_id", "text_id"])


_SCOPES = st.one_of(
    st.builds(export.AllTrials, st.booleans()),
    st.builds(export.OneTrial, st.none() | _SCOPE_IDS, st.none() | _SCOPE_IDS),
    st.builds(export.OneParticipant, st.none() | _SCOPE_IDS),
    st.builds(export.OneText, st.none() | _SCOPE_IDS),
)


@given(combos=_bundle_trials(), scope=_SCOPES)
def test_a_bundle_scope_keeps_only_trials_it_names(combos, scope):
    """`export.scoped_trials` returns rows of the trials it is given, in their
    order, each one the scope names; every trial for `AllTrials`."""
    kept = export.scoped_trials(combos, scope)
    assert list(kept.columns) == list(combos.columns)
    assert kept.index.isin(combos.index).all()
    assert list(kept.index) == [i for i in combos.index if i in set(kept.index)]
    named = {
        export.OneTrial: ("participant_id", "trial_id"),
        export.OneParticipant: ("participant_id",),
        export.OneText: ("text_id",),
    }.get(type(scope), ())
    wanted = [getattr(scope, name) for name in vars(scope)]
    if isinstance(scope, export.AllTrials):
        assert kept.equals(combos)
    elif any(value in (None, "") for value in wanted):
        assert kept.empty
    else:
        for column, value in zip(named, wanted, strict=True):
            assert (kept[column].astype(str) == value).all()
        assert len(kept) == sum(
            all(str(row[c]) == v for c, v in zip(named, wanted, strict=True))
            for _, row in combos.iterrows()
        )


# ✏️ Edit dataset on a dataset that kept a copy of its files.

_KEPT_WORDS_SCHEMA = {
    "trial": "tr",
    "word_id": "wid",
    "text": "txt",
    "left": "L",
    "right": "R",
    "top": "T",
    "bottom": "B",
}
_KEPT_FIXATIONS_SCHEMA = {
    "participant": "subj",
    "trial": "tr",
    "x": "fx",
    "y": "fy",
    "duration": "dur",
}
# One text's word boxes per trial, copied onto every reader of it. The trial
# has a zero-padded number too, and the words a second spelling whose cells
# read as missing to a reader that does not keep them verbatim.
_KEPT_WORDS = pd.DataFrame(
    {
        "tr": ["t1", "t1", "t2"],
        "tr_pad": ["007", "007", "010"],
        "wid": [0, 1, 0],
        "txt": ["The", "cat", "Dogs"],
        "txt_alt": ["NA", "None", "null"],
        "L": [0.0, 50.0, 0.0],
        "R": [40.0, 90.0, 60.0],
        "T": [0.0, 0.0, 0.0],
        "B": [20.0, 20.0, 20.0],
    }
)
# A reader's fixations on a text; another ``TRIAL_INDEX`` for the same text
# is a repeated reading. Positions are pixels, never all within 0–1 (which
# reads as fractions of the screen).
_KEPT_FIXATIONS = st.lists(
    st.tuples(
        st.sampled_from(["p1", "p2"]),
        st.sampled_from(["t1", "t2"]),
        st.integers(min_value=1, max_value=3),
        st.floats(min_value=2, max_value=500, allow_nan=False),
        st.floats(min_value=2, max_value=500, allow_nan=False),
        st.floats(min_value=2, max_value=100, allow_nan=False),
        st.integers(min_value=1, max_value=900),
        st.integers(min_value=1, max_value=900),
    ),
    min_size=1,
    max_size=10,
).map(
    lambda rows: pd.DataFrame(
        rows,
        columns=["subj", "tr", "TRIAL_INDEX", "fx", "fx2", "fy", "dur", "alt"],
    ).assign(
        subj_pad=lambda f: f["subj"].map({"p1": "01", "p2": "002"}),
        tr_pad=lambda f: f["tr"].map({"t1": "007", "t2": "010"}),
    )
)


def _save_edit(entry: dict, pending: dict) -> dict:
    """✅ Save changes on ``entry`` with the ``pending`` mappings."""
    from tests.test_remap import TestStimulusLevelWordsRemap

    problems, saved = TestStimulusLevelWordsRemap._apply(entry, pending)
    assert not problems
    return saved


@settings(max_examples=40, suppress_health_check=[HealthCheck.too_slow])
@given(_KEPT_FIXATIONS, st.sampled_from([(), ("alt",), None]))
def test_saving_an_unchanged_mapping_changes_no_frame(fixations, keep):
    from tests.test_remap import kept_upload_entry

    schemas = {"words": _KEPT_WORDS_SCHEMA, "fixations": _KEPT_FIXATIONS_SCHEMA}
    entry = kept_upload_entry(
        {"words": _KEPT_WORDS, "fixations": fixations}, schemas, keep=keep
    )
    saved = _save_edit(entry, schemas)
    for table in ("words", "fixations", "raw_gaze"):
        pd.testing.assert_frame_equal(saved[table], entry[table])
    assert saved["column_names"] == entry["column_names"]
    assert saved["dropped_columns"] == entry["dropped_columns"]


# A fixation report whose zero-padded session label auto-detection proposes as
# the participant, beside another column that could be.
_RELABELED_FIXATIONS = st.lists(
    st.tuples(
        st.sampled_from(["007", "010", "0012"]),
        st.sampled_from(["a", "b"]),
        st.integers(min_value=1, max_value=3),
        st.floats(min_value=2, max_value=500, allow_nan=False),
        st.floats(min_value=2, max_value=500, allow_nan=False),
        st.integers(min_value=1, max_value=900),
        st.integers(min_value=1, max_value=900),
    ),
    min_size=1,
    max_size=8,
).map(
    lambda rows: pd.DataFrame(
        rows,
        columns=[
            "RECORDING_SESSION_LABEL",
            "subject",
            "TRIAL_INDEX",
            "CURRENT_FIX_X",
            "CURRENT_FIX_Y",
            "CURRENT_FIX_DURATION",
            "DUR_ALT",
        ],
    ).assign(X_ALT=lambda f: f["CURRENT_FIX_X"] + 1)
)


def _as_added(report: bytes, schema: dict, extra: set[str]) -> dict:
    """The entry ➕ Add dataset stores for a fixation report uploaded as
    ``report`` and mapped by ``schema``, keeping ``extra``: read by the add
    screen's plan (`uploads.upload_read_plan`) with the mapped columns named and
    the mapped ids picked, a copy recording what that read took as text."""
    from scanpath_studio.dataio.source_tables import (
        KeptFile,
        KeptTable,
        KeptUpload,
        SourceTable,
        SourceTables,
        convert,
        new_token,
        pack_files,
        read_as_text,
        stored_entry,
    )
    from scanpath_studio.ui import uploads
    from tests.test_remap import Upload

    named = set(data.schema_source_columns(schema))
    picks = tuple(
        sorted(
            c
            for field in data.IDENTITY_SCHEMA_FIELDS
            if schema.get(field)
            for c in data.trial_mapping_columns(schema[field])
        )
    )
    plans = []

    def plan_for(header):
        plans.append(
            uploads.upload_read_plan(
                header,
                "fixations",
                chosen=tuple(sorted(named | extra)),
                identity=picks,
            )
        )
        return plans[-1]

    frame = data.stamp_source(
        data.read_tables(
            [Upload("fixations.csv", report)], plan_for=plan_for, kind="fixations"
        )
    )
    keep = frozenset(data.compute_keep_columns({}, keep_columns=extra))
    sources = SourceTables({TableKind.FIXATIONS: SourceTable(frame, keep)})
    schemas = {"words": None, "fixations": schema, "raw_gaze": None}
    copy = KeptUpload(
        {
            TableKind.FIXATIONS: KeptTable(
                token=new_token(),
                columns=tuple(frame.columns.drop(data.SOURCE_FILE_COLUMN)),
                multi=True,
                read_kind="fixations",
                keep=keep,
                as_text=read_as_text(plans),
                files=pack_files([KeptFile("fixations.csv", report)]),
            )
        }
    )
    return stored_entry(sources, schemas, convert(sources, schemas), copy)


@settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    _RELABELED_FIXATIONS,
    st.booleans(),
    st.sampled_from(
        [{}, {"duration": "DUR_ALT"}, {"x": "X_ALT"}, {"participant": "subject"}]
    ),
)
def test_an_id_column_the_add_read_as_text_is_read_as_text_when_saved(
    fixations, keep_label, change
):
    """A participant mapped away from the column auto-detection proposed, that
    column kept: the add reads it as text, and ✅ Save changes under another
    mapping reads it as adding the files with that mapping would — a
    zero-padded label keeps its zeros."""
    report = fixations.to_csv(index=False).encode()
    proposed = data.propose_fixation_schema(pd.DataFrame(columns=fixations.columns))
    assert proposed["participant"] == "RECORDING_SESSION_LABEL"
    schema = {**proposed, "participant": "subject"}
    extra = {"RECORDING_SESSION_LABEL"} if keep_label else set()
    entry = _as_added(report, schema, extra)
    edited = {**schema, **change}
    saved = _save_edit(entry, {"fixations": edited})
    expected = _as_added(report, edited, extra)
    pd.testing.assert_frame_equal(saved["fixations"], expected["fixations"])
    assert saved["column_names"] == expected["column_names"]
    if keep_label:
        labels = set(saved["fixations"]["RECORDING_SESSION_LABEL"])
        assert labels == set(fixations["RECORDING_SESSION_LABEL"])


@settings(
    max_examples=40,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    _KEPT_FIXATIONS,
    st.sampled_from(["subj", "subj_pad"]),
    st.sampled_from(["tr", "tr_pad"]),
    st.sampled_from(["txt", "txt_alt"]),
    st.sampled_from(["dur", "alt"]),
    st.sampled_from(["fx", "fx2"]),
)
def test_saving_a_mapping_gives_what_loading_the_files_with_it_gives(
    fixations, participant, trial, text, duration, x
):
    """A dataset ``api.add_dataset`` added from files under one mapping, saved
    under another, is the dataset ``load_scanpath_data`` loads from the files
    under that one — a zero-padded id keeps its zeros, a word spelled ``NA``
    stays a word."""
    import tempfile

    from scanpath_studio import api
    from scanpath_studio.dataio.source_tables import KEPT_UPLOAD_KEY

    with tempfile.TemporaryDirectory() as folder:
        words_path = Path(folder) / "words.csv"
        fixations_path = Path(folder) / "fixations.csv"
        _KEPT_WORDS.to_csv(words_path, index=False)
        fixations.to_csv(fixations_path, index=False)
        added = api.load_scanpath_data(
            words_path,
            fixations_path,
            word_schema=_KEPT_WORDS_SCHEMA,
            fixation_schema=_KEPT_FIXATIONS_SCHEMA,
            names="canonical",
        )
        copy = api._kept_files(
            {
                TableKind.WORDS: (words_path, _KEPT_WORDS_SCHEMA),
                TableKind.FIXATIONS: (fixations_path, _KEPT_FIXATIONS_SCHEMA),
                TableKind.RAW_GAZE: (None, None),
            },
            None,
            None,
        )
        entry = {
            "words": added.words,
            "fixations": added.fixations,
            "raw_gaze": pd.DataFrame(),
            "schemas": {
                "words": _KEPT_WORDS_SCHEMA,
                "fixations": _KEPT_FIXATIONS_SCHEMA,
                "raw_gaze": None,
            },
            "column_names": {
                table: names.to_payload() for table, names in added.column_names.items()
            },
            **copy,
        }
        assert KEPT_UPLOAD_KEY in entry
        word_schema = {**_KEPT_WORDS_SCHEMA, "trial": trial, "text": text}
        fixation_schema = {
            **_KEPT_FIXATIONS_SCHEMA,
            "participant": participant,
            "trial": trial,
            "duration": duration,
            "x": x,
        }
        saved = _save_edit(entry, {"words": word_schema, "fixations": fixation_schema})
        loaded = api.load_scanpath_data(
            words_path,
            fixations_path,
            word_schema=word_schema,
            fixation_schema=fixation_schema,
            names="canonical",
        )
    pd.testing.assert_frame_equal(saved["words"], loaded.words)
    pd.testing.assert_frame_equal(saved["fixations"], loaded.fixations)
    assert saved["column_names"] == {
        table: names.to_payload() for table, names in loaded.column_names.items()
    }


#: The shapes `data.frame_fingerprint` returns, as nested tuples of plain
#: values (a `data.FrameKey` is a named tuple, which JSON writes as it
#: writes any tuple, a list):
#: ``Hashed(rows, columns, digest)``, ``EMPTY_KEY`` among them, or
#: ``Assigned(ident)`` whose ident nests further, up to
#: ``("derived", op, digest, label)``.
_FINGERPRINT = st.recursive(
    st.none() | st.integers() | st.booleans() | st.text(max_size=8),
    lambda inner: (
        st.tuples()
        | st.tuples(inner, inner)
        | st.tuples(inner, inner, inner)
        | st.tuples(inner, inner, inner, inner)
    ),
    max_leaves=12,
)


@settings(max_examples=40, suppress_health_check=[HealthCheck.too_slow])
@given(st.tuples(_FINGERPRINT, _FINGERPRINT, _FINGERPRINT))
def test_a_counts_key_comes_back_from_the_recovery_cache_unchanged(fingerprints):
    """A dataset's remembered counts match the same rows after a restart: the
    key the library stores is the key the recovery cache gives back."""
    import tempfile
    from pathlib import Path
    from unittest import mock

    from scanpath_studio.dataio import persistence
    from scanpath_studio.shared.constants import DATASET_COUNTS_STORE_KEY
    from scanpath_studio.ui import app

    with mock.patch.object(app, "frame_fingerprint", side_effect=fingerprints):
        key = app._counts_key(None, None, None)
    store = {"Data": {"key": key, "counts": {"Trials": 2}}}
    with tempfile.TemporaryDirectory() as folder:
        session = {"data_source_choice": "Data", DATASET_COUNTS_STORE_KEY: store}
        persistence.save_state(session, Path(folder))
        restored: dict = {}
        assert persistence.restore_state(restored, Path(folder))
    assert restored[DATASET_COUNTS_STORE_KEY]["Data"]["key"] == key


# --- A head read gives the whole read's first rows ---------------------------

#: The header of a generated table: an integer, a decimal and a word column,
#: each holding one type in every row.
_HEAD_HEADER = ("n", "x", "w")

#: One file of a generated table: its number of records, and which of them
#: are too long for the header.
_HEAD_FILE = st.integers(0, 12).flatmap(
    lambda rows: st.tuples(
        st.just(rows), st.frozensets(st.integers(0, max(rows - 1, 0)), max_size=rows)
    )
)


def _head_rows(rows: int, first: int) -> list[list[str]]:
    """The fields of ``rows`` records numbered from ``first``."""
    return [[str(i), f"{i}.5", f"w{i}"] for i in range(first, first + rows)]


def _head_csv(rows: int, overlong: frozenset[int], labelled: bool, first: int) -> bytes:
    """A CSV of ``rows`` records numbered from ``first``. Labelled, every
    record starts with an R row label; otherwise the records at ``overlong``
    carry two fields the header does not name, so none reads as a label."""
    lines = [",".join(_HEAD_HEADER)]
    for i, fields in enumerate(_head_rows(rows, first)):
        if labelled:
            fields.insert(0, f"r{first + i}")
        elif i in overlong:
            fields += ["extra", "extra"]
        lines.append(",".join(fields))
    return "\n".join([*lines, ""]).encode()


def _head_source(
    files: list[tuple[int, frozenset[int]]], layout: str, labelled: bool, batch: int
) -> typing.Callable[[], io.BytesIO]:
    """A fresh named buffer of ``files`` in ``layout``: the first alone as a
    CSV, or as a Feather file of ``batch`` rows a record batch, or all of
    them as CSVs in a zip."""
    csvs = [
        _head_csv(rows, overlong, labelled, first=100 * i)
        for i, (rows, overlong) in enumerate(files)
    ]
    if layout == "zip":
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as z:
            for i, member in enumerate(csvs):
                z.writestr(f"m{i}.csv", member)
        content = archive.getvalue()
    elif layout == "feather":
        frame = pd.read_csv(io.BytesIO(_head_csv(files[0][0], frozenset(), False, 0)))
        with io.BytesIO() as written:
            frame.to_feather(written, chunksize=batch)
            content = written.getvalue()
    else:
        content = csvs[0]

    def source() -> io.BytesIO:
        buf = io.BytesIO(content)
        buf.name = f"table.{layout}"
        return buf

    return source


@settings(max_examples=200, suppress_health_check=[HealthCheck.too_slow])
@given(
    st.lists(_HEAD_FILE, min_size=1, max_size=4),
    st.sampled_from(["csv", "zip", "feather"]),
    st.booleans(),
    st.integers(1, 5),
    st.integers(1, 8),
)
def test_a_head_read_gives_the_whole_reads_first_rows(
    files, layout, labelled, batch, nrows
):
    """A read stopped at ``nrows`` (✏️ Edit dataset's head of a copy) gives
    the first rows a whole read gives, and the whole read gives the records
    written, less those too long for the header: past such records,
    before the cut and after it, through R row labels on every record,
    through a zip of files of any length, the first shorter than the cut or
    holding no rows at all, and through a Feather file's record batches.

    A head cannot decide what only later rows decide, so the layouts leave
    those out: row labels on the first records but not later ones, a record
    one field too long past the cut of a labelled file, and R's empty last
    column read as no column at all."""
    if layout != "zip":
        files = files[:1]
    labelled = labelled and layout != "feather"
    source = _head_source(files, layout, labelled, batch)
    plan = data.ReadPlan(columns=_HEAD_HEADER)
    head = data.read_table(source(), plan=plan, nrows=nrows)
    full = data.read_table(source(), plan=plan)
    # A zip reads each of its files up to the cut, so its head can run past it.
    pd.testing.assert_frame_equal(head.head(nrows), full.head(nrows))
    written = [
        (int(n), float(x), w)
        for i, (rows, overlong) in enumerate(files)
        for j, (n, x, w) in enumerate(_head_rows(rows, first=100 * i))
        if labelled or layout == "feather" or j not in overlong
    ]
    pd.testing.assert_frame_equal(
        full[list(_HEAD_HEADER)],
        pd.DataFrame(written, columns=list(_HEAD_HEADER)).astype({"w": "str"}),
        check_dtype=bool(written),
        check_index_type=False,
    )


def test_a_head_of_no_rows_from_a_zip_of_several_files_gives_their_columns():
    source = _head_source([(2, frozenset())] * 2, "zip", labelled=False, batch=1)
    plan = data.ReadPlan(columns=_HEAD_HEADER)
    head = data.read_table(source(), plan=plan, nrows=0)
    assert head.empty and list(head.columns) == list(data.read_table(source()).columns)


def test_a_feather_head_of_one_record_batch_holds_its_rows_alone():
    source = _head_source([(12, frozenset())], "feather", labelled=False, batch=12)
    assert len(data.read_table(source(), nrows=3)) == 3


@given(
    st.lists(
        st.lists(st.sampled_from(["a", "b", ""]), min_size=3, max_size=3),
        min_size=1,
        max_size=6,
    )
)
def test_word_versions_partition_readings_into_agreeing_groups(seen):
    """A version contains all and only the readings with its exact word set."""
    rows = [
        {
            "participant_id": f"p{r}",
            "trial_id": "t",
            "text_id": "x",
            "word_id": w,
            "text": word,
        }
        for r, words in enumerate(seen)
        for w, word in enumerate(words)
    ]
    frame = pd.DataFrame(rows)
    versions = aggregation.word_versions(frame, "text_id", "x")
    readings = [(f"p{r}", "t") for r in range(len(seen))]
    if not versions:
        versions = [tuple(readings)]
    assert sorted(k for v in versions for k in v) == sorted(readings)
    assert len(versions) == len({tuple(row) for row in seen})
    for version in versions:
        assert len({tuple(seen[int(p[1:])]) for p, _ in version}) == 1


_PATH_PART = st.text(
    alphabet=st.characters(categories=["L", "N"], include_characters="_-"),
    min_size=1,
    max_size=6,
)


@given(st.lists(st.lists(_PATH_PART, min_size=1, max_size=4), min_size=1, max_size=5))
def test_a_path_and_its_str_get_the_same_source_label(paths):
    """A file given as a `pathlib.Path` and the same file as a `str` are
    labelled alike, so either spelling gives the same readers."""
    as_str = ["/".join(parts) + ".csv" for parts in paths]
    as_path = [Path(p) for p in as_str]
    labels = [data.table_input_label(p) for p in as_path]
    assert labels == [data.table_input_label(p) for p in as_str]
    assert data.source_labels(labels) == data.source_labels(as_str)


# --- Reading measures follow from the fixations ------------------------------

#: One line of five words, 50 px apart; a fixation is a word index, or None
#: for one off the text, and a duration.
_LINE_WORDS = 5
_FIXATION_WALK = st.lists(
    st.tuples(
        # Mostly on the text, so walks go forward, back and forward again.
        st.sampled_from([None, *range(_LINE_WORDS)]),
        st.integers(min_value=1, max_value=600),
    ),
    min_size=1,
    max_size=25,
)


def _reading_oracle(walk):
    """Each word's measures, worked out from the fixation sequence by the
    definitions themselves rather than by the implementation's single walk.

    A visit is an unbroken stretch of fixations on one word; a fixation off
    the text ends it. Durations are whole milliseconds, so sums are exact."""
    first = {}
    visits: dict[int, list[list[int]]] = {}
    previous = None
    for i, (word, duration) in enumerate(walk):
        if word is not None:
            first.setdefault(word, i)
            if previous != word:
                visits.setdefault(word, []).append([])
            visits[word][-1].append(duration)
        previous = word
    on_text = [(i, w, d) for i, (w, d) in enumerate(walk) if w is not None]
    steps = list(itertools.pairwise(w for _, w, _ in on_text))
    expected = {}
    for w in range(_LINE_WORDS):
        if w not in first:
            expected[w] = dict(n=0, total=0, skip=True, reg_in=0, reg_out=False)
            continue
        start = first[w]
        later = [i for i, v, _ in on_text if i > start and v > w]
        end = later[0] if later else len(walk)
        departures = [after for before, after in steps if before == w != after]
        skip = any(first[v] < start for v in first if v > w)
        expected[w] = dict(
            n=sum(len(v) for v in visits[w]),
            total=sum(map(sum, visits[w])),
            ffd=visits[w][0][0],
            fprt=sum(visits[w][0]),
            second=sum(visits[w][1]) if len(visits[w]) > 1 else 0,
            rpd=sum(d for i, _, d in on_text if start <= i < end),
            skip=skip,
            reg_in=sum(after == w < before for before, after in steps),
            reg_out=not skip and bool(departures) and departures[0] < w,
            single=visits[w][0][0] if len(visits[w][0]) == 1 else None,
        )
    return expected


@given(_FIXATION_WALK)
# A word left forwards and regressed from on a later visit: that regression
# is not its first-pass regression out.
@example([(0, 100), (1, 100), (2, 100), (1, 100), (0, 100)])
@settings(max_examples=60)
def test_word_measures_follow_from_the_fixations(walk):
    """For any order of fixations, on the text or off it, each word's FFD,
    first-pass and second-pass time, go-past time, total time, fixation
    count, skip, regressions in and out and single-fixation duration are the
    ones their definitions give — and so FFD ≤ FPRT ≤ RPD and first + second
    pass ≤ total hold throughout."""
    from scanpath_studio import api

    words = pd.DataFrame(
        dict(
            participant_id="p",
            trial_id="t",
            word_id=range(_LINE_WORDS),
            text=[f"w{i}" for i in range(_LINE_WORDS)],
            x=[10.0 + 50 * i for i in range(_LINE_WORDS)],
            y=100.0,
            width=50.0,
            height=20.0,
            line_idx=1,
        )
    )
    fixations = pd.DataFrame(
        [
            dict(
                participant_id="p",
                trial_id="t",
                timestamp_ms=float(1000 * i),
                duration_ms=float(duration),
                x=35.0 + 50 * (word if word is not None else 20),
                y=110.0 if word is not None else 400.0,
            )
            for i, (word, duration) in enumerate(walk)
        ]
    )
    words, fixations = api.load_scanpath_data(words, fixations, names="canonical")
    m = api.compute_word_metrics(words, fixations).set_index("word_id")

    for w, want in _reading_oracle(walk).items():
        row = m.loc[float(w)]
        got = dict(
            n=int(row["n_fixations"]),
            total=float(row["total_fixation_duration_ms"]),
            skip=bool(row["first_pass_skip_flag"]),
            reg_in=int(row["regression_in_count"]),
            reg_out=bool(row["regression_out_flag"]),
        )
        assert bool(row["regression_in_flag"]) == (want["reg_in"] > 0), w
        single = row["single_fixation_duration_ms"]
        if want["n"]:
            got |= dict(
                ffd=float(row["first_fixation_duration_ms"]),
                fprt=float(row["first_pass_gaze_duration_ms"]),
                second=float(row["second_pass_duration_ms"]),
                rpd=float(row["regression_path_duration_ms"]),
                single=None if np.isnan(single) else float(single),
            )
            assert want["ffd"] <= want["fprt"] <= want["rpd"]
            assert want["fprt"] + want["second"] <= want["total"]
        else:
            for column in (
                "first_fixation_duration_ms",
                "first_pass_gaze_duration_ms",
                "regression_path_duration_ms",
                "single_fixation_duration_ms",
            ):
                assert np.isnan(row[column]), (w, column)
        assert got == want, w


# --- A frame's fingerprint is its exact content ------------------------------

_CELL = {
    "n": st.integers(min_value=-(2**40), max_value=2**40),
    "x": st.floats(allow_nan=False, allow_infinity=False, width=64),
    "w": st.text(max_size=6),
}


@st.composite
def _content_frames(draw):
    rows = draw(st.integers(min_value=1, max_value=12))
    columns = draw(st.lists(st.sampled_from(sorted(_CELL)), min_size=1, unique=True))
    return pd.DataFrame(
        {c: draw(st.lists(_CELL[c], min_size=rows, max_size=rows)) for c in columns}
    )


@given(_content_frames(), st.data())
@settings(max_examples=150)
def test_a_fingerprint_names_exactly_one_content(frame, draw):
    """Two frames holding the same cells share a content fingerprint, and a
    frame with one cell changed, its rows in another order, other index
    labels or a column renamed has another."""
    from scanpath_studio.dataio.data import frame_fingerprint

    key = frame_fingerprint(frame)
    assert frame_fingerprint(frame.copy(deep=True)) == key

    row = draw.draw(st.integers(min_value=0, max_value=len(frame) - 1))
    column = draw.draw(st.sampled_from(list(frame.columns)))
    value = draw.draw(_CELL[column])
    if value != frame.at[row, column]:
        changed = frame.copy()
        changed.at[row, column] = value
        assert frame_fingerprint(changed) != key

    order = draw.draw(st.permutations(range(len(frame))))
    shuffled = frame.iloc[list(order)]
    if list(order) != sorted(order):
        assert frame_fingerprint(shuffled) != key

    renamed = frame.rename(columns={column: f"{column}_"})
    assert frame_fingerprint(renamed) != key
    relabelled = frame.set_axis(range(1, len(frame) + 1))
    assert frame_fingerprint(relabelled) != key


@given(st.sampled_from(["ms", "s", "us", "ns"]), st.text(max_size=12))
def test_a_declared_time_unit_wins_over_any_header(unit, header):
    """Whatever a time column's header says, a declared unit is the one read."""
    from scanpath_studio.dataio.data import time_unit_ms

    expected = {"ms": 1.0, "s": 1000.0, "us": 1e-3, "ns": 1e-6}[unit]
    assert time_unit_ms(header, unit) == expected


@given(
    letters=st.integers(min_value=1, max_value=12),
    advance=st.floats(min_value=4.0, max_value=30.0),
    tiling=st.booleans(),
    rtl=st.booleans(),
    data=st.data(),
)
def test_a_landing_letter_is_read_back_by_the_landing_measure(
    letters, advance, tiling, rtl, data
):
    """A fixation placed over letter n of its word, by Word ID alone, reads
    landing position n + 0.5 (the letter's centre) — glyph-tight or tiling,
    left to right or right to left."""
    from scanpath_studio import api
    from scanpath_studio.analysis import measures

    n = data.draw(st.integers(min_value=1, max_value=letters))
    char = "ש" if rtl else "a"
    text = [char * letters, char * 3]
    width = [(letters + tiling) * advance, (3 + tiling) * advance]
    words = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "word_id": [1, 2],
            "text": text,
            "x": [0.0, width[0]],
            "y": 0.0,
            "width": width,
            "height": 20.0,
        }
    )
    fixations = pd.DataFrame(
        {"participant_id": "p", "trial_id": "t", "word_id": [1], "landing_letter": [n]}
    )
    w, f = api.load_scanpath_data(words, fixations, names="canonical")
    # The measure reads the direction the load gave the words.
    base = w[[c for c in [*words.columns, "right_to_left"] if c in w.columns]]
    out = measures.compute_per_word_measures(f, base).set_index("word_id")
    assert out.loc[1, "initial_landing_position"] == pytest.approx(n + 0.5)


@given(
    st.lists(
        st.one_of(
            st.none(),
            st.floats(allow_nan=True, allow_infinity=True),
            st.integers(),
            st.text(max_size=8),
            st.sampled_from(["bold", "BOLD", " normal ", "700"]),
        ),
        min_size=1,
        max_size=12,
    )
)
def test_a_declared_font_weight_is_always_one_plotly_draws(values):
    """Whatever a words table declares, the labels' weights are one per word
    and accepted by Plotly's own validator."""
    import plotly.graph_objects as go

    words = pd.DataFrame({"stimulus_font_weight": pd.Series(values, dtype=object)})
    weights = plots.word_font_weights(words)
    if weights is None:
        return
    assert len(weights) == len(values)
    trace = go.Scatter(
        mode="text", text=[""] * len(values), textfont={"weight": weights}
    )
    assert list(trace.textfont.weight) == weights


#: Pixel positions. Positions that all fall within 1.5 px of the origin read
#: as fractions of the screen and are scaled to it, which is another
#: property's subject.
_POSITION = st.floats(min_value=2, max_value=1000, allow_nan=False, width=32)


@settings(max_examples=25, suppress_health_check=[HealthCheck.too_slow], deadline=None)
@given(
    st.lists(st.tuples(_POSITION, _POSITION), min_size=2, max_size=8),
    st.booleans(),
    st.sampled_from(["Straight", "Arc"]),
)
def test_recorded_saccades_between_the_fixations_draw_the_derived_lines(
    points, snap, shape
):
    """When each recorded saccade runs exactly from its fixation to the next,
    "Recorded" draws the lines "Derived" does, under Snap to line and in
    either shape: the two sources differ only in where the data says the
    saccades went."""
    xs, ys = (list(axis) for axis in zip(*points, strict=True))
    n = len(points)
    fixations = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "fixation_id": range(1, n + 1),
            "x": xs,
            "y": ys,
            "duration_ms": 200,
            "timestamp_ms": [300 * i for i in range(n)],
            "next_saccade_start_x": xs,
            "next_saccade_start_y": ys,
            "next_saccade_end_x": [*xs[1:], np.nan],
            "next_saccade_end_y": [*ys[1:], np.nan],
        }
    )
    words = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "word_id": [1, 2],
            "text": ["a", "b"],
            "x": [0, 500],
            "y": [0, 500],
            "width": [500, 500],
            "height": [500, 500],
        }
    )
    words, fixations = api.load_scanpath_data(words, fixations)
    options = dict(
        fixation_snap_to_line=snap,
        saccade_render_mode=shape,
        saccade_color_mode="By type",
        show_saccade_arrows=False,
    )

    def lines(source: str) -> dict:
        fig = api.plot_scanpath(
            words, fixations, "p", "t", saccade_source=source, **options
        )
        return {
            trace.name: (list(trace.x), list(trace.y))
            for trace in fig.data
            if trace.mode == "lines"
        }

    derived, recorded = lines("Derived"), lines("Recorded")
    assert derived.keys() == recorded.keys()
    for name, (x, y) in derived.items():
        np.testing.assert_allclose(
            np.array(recorded[name], dtype=float),
            np.array((x, y), dtype=float),
            atol=1e-6,
        )


@given(
    st.lists(
        st.tuples(st.sampled_from(["", "a", "b"]), st.integers(1, 500)),
        min_size=1,
        max_size=8,
    )
)
def test_every_public_dataset_is_on_exactly_one_catalogue_entry(specs):
    """However a registry mixes corpora of one dataset and variants of several,
    each dataset is a member of exactly one entry, the entries keep the
    registry's order, and a corpus' trials are its variants' trials added up."""
    registry = {
        f"d{i}": ({"family": family, "variant": f"v{i}"} if family else {})
        | {"published_counts": {"Trials": trials}}
        for i, (family, trials) in enumerate(specs)
    }
    families = {key: {"name": key.upper()} for key in ("a", "b")}
    entries = dataset_table.catalogue_entries(registry, families)
    members = [m for entry in entries for m in entry.members]
    assert sorted(members) == sorted(registry)
    firsts = [entry.members[0] for entry in entries]
    assert firsts == [t for t in registry if t in firsts]
    for entry in entries:
        assert entry.counts["Trials"] == sum(
            registry[m]["published_counts"]["Trials"] for m in entry.members
        )


#: The ⚙ Playback slider's speeds, as a released link or settings file may
#: name them.
_RELEASED_PLAYBACK_SPEEDS = (0.25, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0, 8.0)


@given(
    st.one_of(
        st.sampled_from(_RELEASED_PLAYBACK_SPEEDS),
        st.floats(min_value=0, max_value=16, allow_nan=False),
    )
)
@example(3.3)
@example(1.0000000001)
def test_a_playback_speed_is_accepted_only_when_the_slider_offers_it(speed):
    """A link's ``playback_speed=`` resolves to the slider option it is close
    to, and anything else is rejected rather than wedging the slider."""
    released = [s for s in _RELEASED_PLAYBACK_SPEEDS if math.isclose(speed, s)]
    if released:
        assert settings_kinds.parse_playback_speed(speed) == released[0]
        assert settings_kinds.parse_playback_speed(str(speed)) == released[0]
        return
    assume(not any(math.isclose(speed, s) for s in PLAYBACK_SPEED_OPTIONS))
    with pytest.raises(ValueError, match="slider offers"):
        settings_kinds.parse_playback_speed(speed)


def test_the_slider_still_offers_every_released_playback_speed():
    assert set(_RELEASED_PLAYBACK_SPEEDS) <= set(PLAYBACK_SPEED_OPTIONS)


# --- The highlight outline groups words into lines as colour-by-line does ----


@st.composite
def _word_lines(draw):
    """Words laid out on a few lines, each word with its own height (mixed
    scripts, a bold title), some of them highlighted."""
    rows = []
    for line in range(draw(st.integers(1, 4))):
        baseline = 100.0 + 60.0 * line
        x = 10.0
        for _ in range(draw(st.integers(1, 6))):
            height = draw(st.floats(14.0, 30.0))
            width = draw(st.floats(10.0, 60.0))
            rows.append(
                {
                    "x": x,
                    "y": baseline - height,
                    "width": width,
                    "height": height,
                    "flag": draw(st.booleans()),
                }
            )
            x += width
    words = pd.DataFrame(rows)
    assume(words["flag"].any())
    return words


@given(_word_lines())
def test_the_highlight_outline_draws_one_box_per_colour_by_line_line(words):
    """Agreement, whatever the layout: one outline per line that
    `measures.cluster_word_lines` (colour by line) finds among the highlighted
    words, spanning exactly those words."""
    lines = measures.cluster_word_lines(words)
    flagged = lines[words["flag"]]
    shapes = plots.build_critical_span_overlay(words, "flag")
    assert len(shapes) == flagged.nunique()
    for shape, (_, members) in zip(
        sorted(shapes, key=lambda s: s["y0"]),
        sorted(words[words["flag"]].groupby(flagged), key=lambda g: g[1]["y"].min()),
        strict=True,
    ):
        assert shape["y0"] == pytest.approx(members["y"].min())
        assert shape["x0"] == pytest.approx(members["x"].min())


# --- The trial's first-pass time adds up its words' first runs ---------------


@st.composite
def _one_reading(draw):
    """One reading of a six-word line: a fixation sequence that regresses,
    refixates and leaves the text at random, its rows in any order."""
    words = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "word_id": [float(w) for w in range(1, 7)],
            "text": [f"w{w}" for w in range(1, 7)],
            "x": [100.0 * w for w in range(6)],
            "y": 100.0,
            "width": 100.0,
            "height": 30.0,
        }
    )
    targets = draw(
        st.lists(st.one_of(st.none(), st.integers(1, 6)), min_size=1, max_size=25)
    )
    assume(any(t is not None for t in targets))
    durations = draw(
        st.lists(st.integers(50, 400), min_size=len(targets), max_size=len(targets))
    )
    fixations = pd.DataFrame(
        {
            "participant_id": "p",
            "trial_id": "t",
            "word_id": [np.nan if t is None else float(t) for t in targets],
            "x": [900.0 if t is None else 100.0 * (t - 1) + 50 for t in targets],
            "y": 115.0,
            "duration_ms": [float(d) for d in durations],
            "timestamp_ms": [500.0 * i for i in range(len(targets))],
            "order_in_trial": list(range(1, len(targets) + 1)),
        }
    )
    # A nullable column (an Int64 parquet, numeric-string Word IDs) as well
    # as plain floats: a blank must end a visit in each.
    dtype = draw(st.sampled_from(["float64", "Float64", "Int64"]))
    fixations["word_id"] = fixations["word_id"].astype(dtype)
    order = draw(st.permutations(range(len(fixations))))
    return words, fixations.iloc[list(order)].reset_index(drop=True)


@given(_one_reading())
def test_the_trial_first_pass_time_is_the_sum_of_its_words_first_runs(reading):
    words, fixations = reading
    per_word = measures.compute_per_word_measures(fixations, words)
    trial = aggregation.trial_summary_table(words, fixations).iloc[0]
    first_runs = per_word["first_pass_gaze_duration_ms"].fillna(0).sum()
    totals = per_word["total_fixation_duration_ms"].fillna(0).sum()
    assert trial["first_pass_ms"] == pytest.approx(first_runs)
    assert trial["first_pass_ms"] + trial["rereading_ms"] == pytest.approx(totals)


def test_a_taller_word_on_a_highlighted_line_shares_its_outline():
    """A title word taller than the words beside it, bottom-aligned on one
    line: one outline, as colour by line sees one line."""
    words = pd.DataFrame(
        {
            "x": [10.0, 130.0, 230.0],
            "y": [60.0, 74.0, 74.0],
            "width": [120.0, 100.0, 100.0],
            "height": [36.0, 22.0, 22.0],
            "flag": [True, True, False],
        }
    )
    (shape,) = plots.build_critical_span_overlay(words, "flag")
    assert (shape["x0"], shape["x1"]) == (10.0, 230.0)
    assert (shape["y0"], shape["y1"]) == (60.0, 96.0)


@given(
    st.lists(st.one_of(st.none(), st.integers(1, 4)), min_size=1, max_size=30),
    st.sampled_from(["float64", "Float64", "Int64"]),
)
def test_a_blank_ends_a_word_visit_in_every_dtype(targets, dtype):
    """A visit is an unbroken stretch on one word; a fixation outside every
    word is a visit of its own and ends the one before it."""
    expected, previous, visit = [], object(), 0
    for target in targets:
        if target is None or target != previous:
            visit += 1
        expected.append(visit)
        previous = target
    word = pd.Series([np.nan if t is None else float(t) for t in targets]).astype(dtype)
    assert measures.word_visits(word).tolist() == expected
    runs = measures.materialize_runs(
        pd.DataFrame(
            {"word_id": word, "timestamp_ms": np.arange(len(targets), dtype=float)}
        )
    )
    assert runs["word_runid"].astype(int).tolist() == expected


@given(
    present=st.sets(st.sampled_from(data.TEXT_ID_COLUMNS)),
    mapped=st.sampled_from([True, False, None]),
    trial_fallback=st.booleans(),
)
def test_a_trial_id_fallback_never_names_a_text(present, mapped, trial_fallback):
    """`data.text_column` picks the most specific text column a frame
    carries, and none at all when its ``text_id`` is only the trial-id
    fallback, unless asked for that fallback."""
    frame = pd.DataFrame({column: ["x"] for column in present})
    if mapped is not None:
        frame[data.TEXT_ID_MAPPED] = mapped
    first = next((c for c in data.TEXT_ID_COLUMNS if c in present), None)
    expected = None if mapped is False and not trial_fallback else first
    assert data.text_column(frame, trial_fallback=trial_fallback) == expected


_SWITCH_SPELLINGS = sorted(SWITCH_ON | SWITCH_OFF)


@st.composite
def _switch_text(draw):
    """An on/off spelling in any case with stray blanks, or any other text."""
    if draw(st.booleans()):
        word = draw(st.sampled_from(_SWITCH_SPELLINGS))
        cased = "".join(
            ch.upper() if draw(st.booleans()) else ch.lower() for ch in word
        )
        pad = st.sampled_from(["", " ", "\t"])
        return draw(pad) + cased + draw(pad)
    return draw(st.text(alphabet="01abcdefnorstuy -", max_size=8))


@settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(_switch_text())
def test_every_switch_reads_one_on_off_vocabulary(monkeypatch, tmp_path, raw):
    """Every on/off switch a user types, an environment variable, a link
    param or a CLI value, reads the same spellings the same way: what
    `constants.parse_switch` says, or its own default (or a refusal) for
    anything else."""
    from scanpath_studio.cli import _parse_style_spec
    from scanpath_studio.dataio import persistence
    from scanpath_studio.figures.settings_kinds import coerce_bool
    from scanpath_studio.shared import constants
    from scanpath_studio.ui import dataset_registry, empty_start

    assert SWITCH_ON == {"1", "true", "yes", "on"}
    assert SWITCH_OFF == {"0", "false", "no", "off"}
    flag = constants.parse_switch(raw)
    spelled = raw.strip().lower()
    assert flag is (
        True if spelled in SWITCH_ON else False if spelled in SWITCH_OFF else None
    )

    for name in (
        constants.EXPERIMENTAL_ENV_VAR,
        "SCANPATH_PUBLIC_DATASETS",
        dataset_registry.LOCAL_FS_ENV,
        empty_start.OPEN_EMPTY_ENV,
    ):
        monkeypatch.setenv(name, raw)
    assert constants.experimental_features_enabled() is (flag is True)
    assert dataset_registry.public_datasets_enabled() is (flag is not False)
    # Outside a Streamlit server an unset folder switch is on.
    assert dataset_registry.local_filesystem_enabled() is (flag is not False)
    persist_env = {persistence.PERSIST_ENV_VAR: raw}
    expected_override = "" if flag is None else "on" if flag else "off"
    status = persistence.cache_status(tmp_path, environ=persist_env)
    assert status["override"] == expected_override
    if flag is not None:
        assert empty_start.opens_empty() is flag
        assert persistence.persistence_enabled("", persist_env) is flag

    if flag is None:
        with pytest.raises(ValueError, match="not an on/off value"):
            coerce_bool(raw)
        with pytest.raises(SystemExit):
            _parse_style_spec([f"hollow_fixations={raw}"], "--style-a")
    else:
        assert coerce_bool(raw) is flag
        assert _parse_style_spec([f"hollow_fixations={raw}"], "--style-a") == {
            "hollow_fixations": flag
        }


@given(
    st.lists(
        st.tuples(st.sampled_from(["p1", "p2", "p3"]), st.sampled_from(["t1", "t2"])),
        min_size=1,
        max_size=6,
        unique=True,
    ),
    st.sampled_from(["x", "y"]),
)
def test_a_shared_trial_id_names_every_reader_in_the_compare_picker(pairs, text):
    """Each option is its own label, and a trial id listed for several readers
    names each of them, the first included, so no reader of it goes unnamed."""
    from scanpath_studio.ui.trial_picker import build_comparison_options

    combos = pd.DataFrame(pairs, columns=["participant_id", "trial_id"])
    combos["text_id"] = text
    options = build_comparison_options(combos, "p1", "t1", "x")
    labels = [label for *_ids, label, _markers in options]
    assert len(set(labels)) == len(options) == len(pairs)
    readers = combos.groupby("trial_id")["participant_id"].nunique()
    for participant, trial, label, _markers in options:
        if readers[trial] > 1:
            assert f"{trial} [{participant}]" in label
        else:
            assert label.endswith(trial)


@given(
    st.lists(
        st.tuples(
            st.sampled_from(["p", "q"]),
            st.sampled_from(["t1", "t2", "t3"]),
            st.lists(st.sampled_from(["A", "B", "C"]), max_size=3),
        ),
        min_size=1,
        max_size=6,
        unique_by=lambda reading: reading[:2],
    )
)
def test_texts_taken_from_the_words_go_back_to_their_fallback(readings):
    """A fixations table with no Text ID takes each reading's (participant ×
    trial) text from the Words table when every reading's words name exactly
    one, else keeps every trial id; taking them twice takes the same, and
    dropping them gives the fallback back (so ✏️ Edit dataset can take them
    afresh)."""
    fixations = pd.DataFrame(
        {
            "participant_id": [p for p, _, _ in readings],
            "trial_id": [t for _, t, _ in readings],
            "text_id": [t for _, t, _ in readings],
            data.TEXT_ID_MAPPED: False,
        }
    )
    words = pd.DataFrame(
        [
            {"participant_id": p, "trial_id": t, "text_id": text}
            for p, t, texts in readings
            for text in texts
        ],
        columns=["participant_id", "trial_id", "text_id"],
    ).assign(**{data.TEXT_ID_MAPPED: True})
    adopted, _ = data.adopt_reading_texts(words, fixations)
    if all(len(set(texts)) == 1 for _, _, texts in readings):
        expected = [texts[0] for _, _, texts in readings]
    else:
        expected = [t for _, t, _ in readings]
    assert adopted["text_id"].tolist() == expected
    again, _ = data.adopt_reading_texts(words, data._drop_adopted_texts(adopted))
    pd.testing.assert_frame_equal(again, adopted)
    restored = data._drop_adopted_texts(adopted)
    assert restored["text_id"].tolist() == fixations["text_id"].tolist()
    assert not restored[data.TEXT_ID_MAPPED].any()


@given(
    st.lists(
        st.tuples(
            st.floats(0, 2000, allow_nan=False),
            st.floats(0, 5, allow_nan=False),
            st.one_of(st.floats(-50, 2000, allow_nan=False), st.just(math.nan)),
        ),
        min_size=2,
        max_size=30,
    ),
    st.sampled_from(["x", "y"]),
    st.booleans(),
)
def test_a_position_over_time_sequence_rests_flat_for_each_fixation(
    rows, position, time_across
):
    """On a position-over-time chart the sequence line is a staircase: for every
    fixation, in reading order, a flat step at its position from its onset to its
    end (its onset alone when the duration is unknown), whichever axis is time."""
    from scanpath_studio.figures.chart_axes import ELAPSED

    pos, onset, duration = (np.array(column, dtype=float) for column in zip(*rows))
    fixations = pd.DataFrame(
        {
            "order_in_trial": np.arange(len(rows))[::-1],
            position: pos,
            ELAPSED: onset,
            "duration_ms": duration,
        }
    )
    fields = (ELAPSED, position) if time_across else (position, ELAPSED)
    (line,) = plots._chart_lines(
        fixations,
        fields,
        show_saccades=True,
        show_fixations=False,
        saccade_color="black",
        saccade_style="solid",
        saccade_width=1.0,
        opacity=1.0,
        fixation_color=None,
    )
    times, places = (line.x, line.y) if time_across else (line.y, line.x)
    order = np.argsort(fixations["order_in_trial"].to_numpy(), kind="stable")
    end = onset + np.where(duration >= 0, duration / 1000, 0.0)
    assert np.asarray(places).tolist() == np.repeat(pos[order], 2).tolist()
    assert np.allclose(np.asarray(times)[0::2], onset[order])
    assert np.allclose(np.asarray(times)[1::2], end[order])


_STYLE_TEXT = st.text(
    st.characters(blacklist_categories=("Cs",), blacklist_characters="<>"), max_size=40
)
_STYLE_NUMBER = st.floats(min_value=0.01, max_value=1e6, allow_nan=False)
_STYLE_RANGE = st.tuples(
    st.floats(-1e6, 1e6, allow_nan=False), st.floats(0.01, 1e6, allow_nan=False)
).map(lambda pair: [pair[0], pair[0] + pair[1]])


@given(
    st.fixed_dictionaries(
        {},
        optional={
            "height": st.integers(1, 4000),
            "chart_title": _STYLE_TEXT,
            "x_axis_title": _STYLE_TEXT,
            "y_axis_title": _STYLE_TEXT,
            "y_axis_title_position": st.sampled_from(["side", "above"]),
            "x_tick_count": st.integers(1, 50),
            "y_tick_step": _STYLE_NUMBER,
            "x_tick_suffix": _STYLE_TEXT,
            "x_range": _STYLE_RANGE,
            "y_range": _STYLE_RANGE,
            "legend": st.fixed_dictionaries(
                {
                    "position": st.sampled_from(figure_style.LEGEND_POSITIONS),
                    "arrangement": st.sampled_from(figure_style.LEGEND_ARRANGEMENTS),
                    "size": st.none() | st.integers(1, 200),
                }
            ),
            "legend_names_colored": st.booleans(),
            "font_color": st.from_regex(r"#[0-9a-f]{6}", fullmatch=True),
            "marker_size": _STYLE_NUMBER,
            "marker_opacity": st.floats(min_value=0.01, max_value=1),
            "trend_line_width": _STYLE_NUMBER,
            "error_bar_width": _STYLE_NUMBER,
            "axis_lines": st.booleans(),
        },
    )
)
def test_a_corpus_figure_style_round_trips_through_a_recipe(values):
    """What a recipe's ``figure`` entry records, read back, is the same style,
    and writing it again writes the same entry."""
    style = corpus_style.from_mapping(values)
    written = json.loads(json.dumps(style.to_mapping()))
    assert corpus_style.from_mapping(written) == style
    assert corpus_style.from_mapping(written).to_mapping() == written


@given(st.lists(st.text(max_size=12) | st.none(), max_size=8))
def test_a_word_is_as_long_as_its_letters(words):
    """Counting the letters once per spelling gives each row its own word's
    count, and a word with none gets no length."""
    from scanpath_studio.analysis.aggregation import word_letters

    got = word_letters(pd.Series(words, dtype=object)).tolist()
    for word, length in zip(words, got, strict=True):
        count = 0 if word is None else sum(ch.isalpha() for ch in word)
        assert length == count if count else np.isnan(length)


_SAMPLE_REPORT_GAZE = ["AVERAGE_GAZE_X", "LEFT_GAZE_X", "RIGHT_GAZE_X"]
_GAZE_X_CANDIDATES = FIELD[TableKind.RAW_GAZE, "x"].candidates


@given(
    columns=st.lists(st.sampled_from(_SAMPLE_REPORT_GAZE), unique=True, min_size=1),
    filled=st.lists(st.booleans(), min_size=3, max_size=3),
    rows=st.integers(min_value=0, max_value=4),
    blank=st.sampled_from([".", "", " . ", None]),
)
def test_an_empty_gaze_column_gives_way_to_one_with_values(
    columns, filled, rows, blank
):
    """X goes to the first candidate whose column holds a value; with none
    holding one, to the first candidate, as without ``skip_empty``."""
    frame = pd.DataFrame(
        {
            name: ["101.5" if full else blank for _ in range(rows)]
            for name, full in zip(columns, filled, strict=False)
        },
        dtype=object,
    )
    order = [name for name in _SAMPLE_REPORT_GAZE if name in columns]
    holding = [
        name for name, full in zip(columns, filled, strict=False) if full and rows
    ]
    picked = data.pick_column(frame, _GAZE_X_CANDIDATES, skip_empty=True)
    if holding:
        assert picked == next(name for name in order if name in holding)
    else:
        assert picked == data.pick_column(frame, _GAZE_X_CANDIDATES) == order[0]


_EVENT_ROWS = st.lists(
    st.tuples(
        st.sampled_from(
            ["Fixation", "fixation", "Saccade", "Blink", "0", "1", 0.0, 1.0, None]
        ),
        st.one_of(st.none(), st.integers(1, 4)),
        st.sampled_from(["L", "R"]),
    ),
    min_size=1,
    max_size=30,
)


def _names_a_fixation(event: object) -> bool:
    if isinstance(event, float):
        return event == 0
    return isinstance(event, str) and event.casefold() in {"fixation", "0"}


@given(rows=_EVENT_ROWS, repeat_labels=st.booleans())
def test_an_event_type_reads_each_fixation_once(rows, repeat_labels):
    """Under an *Event type*, the rows read are fixations, each once: rows of
    one fixation ID at one position are its gaze samples, while an ID used by
    both eyes (another position) or a row with no ID is a fixation of its own.
    A column with no fixation in it reads every row rather than none, and
    repeated index labels change nothing."""
    raw = pd.DataFrame(
        {
            "participant": "p1",
            "trial": "t1",
            "event": pd.Series([event for event, _, _ in rows], dtype=object),
            "index": pd.Series([index for _, index, _ in rows], dtype=object),
            "x": [100.0 if eye == "L" else 200.0 for _, _, eye in rows],
        }
    )
    if repeat_labels:  # a caller's concatenated frames repeat index labels
        raw.index = [i // 2 for i in range(len(raw))]
    schema = {
        "participant": "participant",
        "trial": "trial",
        "event_type": "event",
        "fixation_id": "index",
        "x": "x",
    }
    keep = data.fixation_events(raw, schema, table="Fixations").keep
    is_fixation = raw["event"].map(_names_a_fixation).astype(bool)
    if not is_fixation.any():
        assert keep.all()
        return
    keep, is_fixation = keep.to_numpy(), is_fixation.to_numpy()
    assert not keep[~is_fixation].any()
    read = raw[keep]
    fixations = raw[is_fixation]
    assert read["index"].isna().sum() == fixations["index"].isna().sum()
    with_id = fixations.dropna(subset=["index"])
    assert sorted(map(tuple, read.dropna(subset=["index"])[["index", "x"]].values)) == (
        sorted(set(map(tuple, with_id[["index", "x"]].values)))
    )


@given(
    rows=st.lists(
        st.tuples(st.sampled_from(["p1", "p2"]), st.sampled_from(["L", "R"])),
        min_size=1,
        max_size=30,
    ),
    eye=st.sampled_from(["L", "R"]),
)
def test_one_eye_is_numbered_from_one_in_time_order(rows, eye):
    """Choosing an eye keeps that eye's rows, in their order, numbered 1, 2, …
    per reading; choosing it again changes nothing."""
    frame = pd.DataFrame(
        {
            "participant_id": [p for p, _ in rows],
            "trial_id": "t1",
            "eye": [e for _, e in rows],
        }
    )
    frame["order_in_trial"] = frame.groupby("participant_id").cumcount() + 1
    if eye not in set(frame["eye"]):
        return
    kept = data.choose_eye(frame, eye)
    assert set(kept["eye"]) == {eye}
    for _, reading in kept.groupby("participant_id"):
        assert reading["order_in_trial"].tolist() == list(range(1, len(reading) + 1))
    assert data.choose_eye(kept, eye).equals(kept)


_DERIVE_TITLES = st.sampled_from([None, "Words table", "Fixations", "Raw gaze"])


@given(
    table=_DERIVE_TITLES,
    column=st.sampled_from(["source_file", "label", "source_file_2"]),
    split=st.booleans(),
    delimiter=st.text(min_size=1, max_size=3),
    group=st.from_regex(r"[a-z][a-z_]{0,8}", fullmatch=True),
    lower=st.booleans(),
)
def test_a_recorded_derive_line_reads_back_as_the_rule_a_script_writes(
    table, column, split, delimiter, group, lower
):
    """Share → Code writes each line the import screen applied as a
    ``derive=`` rule (`derive_rules.api_rule`); read back, the rule makes the
    same columns from the same table as the line."""
    from scanpath_studio.dataio.derive_rules import api_rule, parse_derive
    from scanpath_studio.dataio.source_tables import REGEX_MODE, SPLIT_MODE

    line = {
        "table": table,
        "column": column,
        "mode": SPLIT_MODE if split else REGEX_MODE,
        "delimiter": delimiter if split else None,
        "pattern": None if split else rf"(?P<{group}>.+)",
        "lower": lower and not split,
    }
    rule = api_rule(line)
    assert rule is not None
    (recorded,) = parse_derive(line)
    (written,) = parse_derive(rule)
    assert (written.table, written.line) == (recorded.table, recorded.line)
    assert not written.recorded


@given(
    rules=st.lists(
        st.one_of(
            st.from_regex(r"\(\?P<[a-z]{1,6}>\.\+\)[-_ ]?[a-z]{0,4}", fullmatch=True),
            st.builds(
                lambda delimiter: {"split": delimiter},
                st.text(st.characters(codec="ascii"), min_size=1, max_size=3),
            ),
            st.builds(
                lambda table, group, lower: {
                    "table": table,
                    "pattern": rf"(?P<{group}>.+)",
                    "lower": lower,
                },
                st.sampled_from(["words", "fixations", "raw_gaze"]),
                st.from_regex(r"[a-z][a-z_]{0,8}", fullmatch=True),
                st.booleans(),
            ),
        ),
        min_size=1,
        max_size=3,
    ),
    flag=st.sampled_from(
        [
            ("--derive", ""),
            ("--compare-derive", ""),
            ("--compare-derive", "c"),
            ("--compare-derive", "d"),
        ]
    ),
)
def test_derive_rules_read_back_from_the_flags_share_writes(rules, flag):
    """Share → Code writes a dataset's ``derive=`` rules as ``--derive`` (B's
    as ``--compare-derive``, C's as ``--compare-derive-c``); ``render`` reads
    them back as the same rules, in the same order."""
    from scanpath_studio import cli
    from scanpath_studio.dataio.derive_rules import parse_derive
    from scanpath_studio.figures.code_snippet import _derive_cli

    name, letter = flag
    argv = _derive_cli({"derive": rules}, name, letter)
    args = cli._render_parser().parse_args(["--sample", *argv])
    dest = name.lstrip("-").replace("-", "_") + (f"_{letter}" if letter else "")
    assert parse_derive(getattr(args, dest)) == parse_derive(rules)


@given(st.integers(1, 20_000), st.integers(1, 20_000))
def test_a_screen_size_reads_back_however_it_is_written(width, height):
    for written in ([width, height], (width, height), f"{width}x{height}"):
        assert data.declared_screen_size({"screen_size": written}) == (width, height)


@given(
    st.lists(st.floats(0, 1, allow_nan=False), min_size=2, max_size=20),
    st.integers(100, 5000),
    st.integers(100, 5000),
)
def test_screen_fractions_scale_into_the_screen(fractions, width, height):
    assume(any(0 < f < 1 for f in fractions))
    raw = pd.DataFrame(
        {"trial": "t1", "duration": 100, "FPOGX": fractions, "FPOGY": fractions}
    )
    schema = {
        "trial": "trial",
        "duration": "duration",
        "x": "FPOGX",
        "y": "FPOGY",
        "screen_size": [width, height],
    }
    with pytest.warns(UserWarning, match="fractions of the screen"):
        frame = data.normalize(TableKind.FIXATIONS, raw, schema).frame
    assert frame["x"].between(0, width).all()
    assert frame["y"].between(0, height).all()
    assert frame["x"].to_numpy() == pytest.approx(np.array(fractions) * width)


_FIXATION_SETUP_FIELDS = (
    "participant",
    "trial",
    "text_id",
    "word_id",
    "x",
    "y",
    "duration",
    "timestamp",
)


@settings(max_examples=60, deadline=None)
@given(
    schema=st.dictionaries(
        st.sampled_from(_FIXATION_SETUP_FIELDS),
        st.from_regex(r"[A-Za-z][A-Za-z0-9_ ]{0,12}", fullmatch=True),
        min_size=1,
    ),
    as_file=st.booleans(),
)
def test_a_saved_setups_mapping_reads_back_as_the_mapping_saved(
    schema, as_file, tmp_path_factory
):
    """The mapping the import screen writes into a setup file
    (`MappingDocument.keys_for_setup`) is the one ``setup_file=`` loads with,
    whether the file or its parsed contents are given."""
    from scanpath_studio.dataio.data_fields import TableKind
    from scanpath_studio.dataio.mapping_document import MappingDocument
    from scanpath_studio.dataio.setup_file import read_setup_file

    saved = MappingDocument({TableKind.FIXATIONS: dict(schema)}).keys_for_setup()
    config = {"column_mapping": saved}
    source: object = config
    if as_file:
        source = tmp_path_factory.mktemp("setup") / "setup.json"
        source.write_text(json.dumps(config))
    setup = read_setup_file(source)
    assert setup.saved(TableKind.FIXATIONS) == schema
    assert setup.saved(TableKind.WORDS) is None


_RDA_TEXT = st.one_of(st.none(), st.text(max_size=8))
_RDA_INT = st.one_of(st.just(rda_fixtures.NA_INT), st.integers(-(2**31) + 1, 2**31 - 1))
_RDA_REAL = st.floats(allow_nan=False, width=64)


@settings(max_examples=60, deadline=None)
@given(
    data=st.integers(1, 12).flatmap(
        lambda n: st.tuples(
            st.lists(_RDA_INT, min_size=n, max_size=n),
            st.lists(_RDA_REAL, min_size=n, max_size=n),
            st.lists(_RDA_TEXT, min_size=n, max_size=n),
        )
    ),
    rows=st.sampled_from(["short", "altrep"]),
)
def test_an_r_data_frame_reads_back_value_for_value(tmp_path_factory, data, rows):
    """Whatever a data frame holds, the reader gives back the same values."""
    ints, reals, texts = data
    path = rda_fixtures.frame_file(
        tmp_path_factory.mktemp("rda"),
        {
            "i": rda_fixtures.int_col(ints),
            "r": rda_fixtures.real_col(reals),
            "s": rda_fixtures.str_col(texts),
        },
        rows=rows,
    )
    frame = read_rda(path)["df"]
    assert len(frame) == len(ints)
    assert [None if pd.isna(v) else int(v) for v in frame["i"]] == [
        None if v == rda_fixtures.NA_INT else v for v in ints
    ]
    assert frame["r"].tolist() == reals
    assert [None if pd.isna(v) else v for v in frame["s"]] == texts


_HEX_COLORS = st.from_regex(r"#[0-9a-fA-F]{6}", fullmatch=True)


@given(st.none() | st.tuples(_HEX_COLORS, _HEX_COLORS))
def test_a_recording_setups_colors_read_back_as_saved(colors):
    from scanpath_studio.dataio.experimental_setup import SetupSnapshot

    text, background = colors or (None, None)
    setup = SetupSnapshot(text_color=text, background_color=background)
    assert SetupSnapshot.from_dict(setup.to_dict()) == setup


# A dataset's name is typed or read from a UTF-8 file, so it never holds a
# lone surrogate (Arrow-backed strings can't store one).
_STACKED_NAME = st.text(
    alphabet=st.one_of(
        st.sampled_from("_\\:,·"), st.characters(blacklist_categories=("Cs",))
    ),
    max_size=12,
).filter(str.strip)


@given(
    st.lists(
        st.tuples(
            _STACKED_NAME,
            st.lists(st.sampled_from(["p1", "p2", "1", "x · y"]), max_size=4),
        ),
        min_size=1,
        max_size=4,
        unique_by=lambda dataset: dataset[0],
    )
)
def test_combined_datasets_keep_every_row_and_tell_their_readers_apart(datasets):
    """Stacking datasets loses no row, and each dataset's rows come back as
    they were: the first under its own participant IDs, the others' read
    back from the qualified ones. No two of the other datasets share a
    reader. (The first keeps its raw IDs, so one that already reads
    *dataset · participant* can match another's; no loader writes one.)"""
    tables = {
        name: (
            pd.DataFrame(
                {
                    "participant_id": readers,
                    "trial_id": "t1",
                    "text_id": "story",
                    "word_id": range(len(readers)),
                    "total_fixation_duration_ms": 200.0,
                }
            ),
            None,
        )
        for name, readers in datasets
    }
    words, _ = aggregation.combine_datasets(tables)
    assert len(words) == sum(len(readers) for _, readers in datasets)
    readers_of = {}
    for index, (name, readers) in enumerate(datasets):
        rows = words[words[aggregation.DATASET_COLUMN] == name]
        ids = rows["participant_id"].astype(str).tolist()
        if index:
            prefix = f"{name} · "
            assert all(i.startswith(prefix) for i in ids)
            ids = [i.removeprefix(prefix) for i in ids]
        assert ids == readers
        readers_of[name] = set(rows["participant_id"].astype(str))
    for (a, ids_a), (b, ids_b) in itertools.combinations(readers_of.items(), 2):
        if datasets[0][0] not in (a, b):
            assert not ids_a & ids_b, (a, b)


@given(st.text(max_size=40))
def test_a_menu_targets_the_class_streamlit_puts_on_a_keyed_element(key):
    """`context_menu.css_key` spells `st-key-<key>` as Streamlit does: every
    character outside ``[A-Za-z0-9_-]`` becomes one ``-``, and applying it to
    its own output's key part changes nothing."""
    cls = context_menu.css_key(key)
    assert cls.startswith("st-key-")
    body = cls.removeprefix("st-key-")
    assert len(body) == len(key.strip())
    assert all(c.isascii() and (c.isalnum() or c in "_-") for c in body)
    assert context_menu.css_key(body) == cls


@given(st.text(alphabet="ab /\\{}._", max_size=30))
def test_image_files_reads_back_what_it_wrote(path):
    """*Image files* (`app.split_stimulus_path`) splits a path into a folder and
    a file-name pattern; written back (`join_stimulus_path`) and split again,
    it gives the same folder and pattern, so the field never drifts on rerun."""
    from scanpath_studio.ui import app

    folder, pattern = app.split_stimulus_path(path)
    again = app.split_stimulus_path(app.join_stimulus_path(folder, pattern))
    assert app._stimulus_pair(*again) == app._stimulus_pair(folder, pattern)


@example("/imgs/{text_id}.png")
@example("C:\\imgs\\{trial_id}.png")
@given(st.text(alphabet="ab/{}._", max_size=20))
def test_a_folder_and_a_field_pattern_make_one_path(path):
    """A path whose folder holds no ``{field}`` is the folder up to the last
    separator before the first ``{``, and the rest is the pattern."""
    from scanpath_studio.ui import app

    assume("{" in path)
    folder, pattern = app.split_stimulus_path(path)
    assert "{" in pattern
    assert "{" not in folder


_TABLE_SETTINGS = st.fixed_dictionaries(
    {},
    optional={
        "missing_codes": st.lists(
            st.integers(-99999, 99999)
            | st.floats(-1e6, 1e6, allow_nan=False).filter(lambda x: x != int(x)),
            max_size=4,
            unique=True,
        ),
        "drop_repeated_rows": st.booleans(),
        "encoding": st.sampled_from([None, "utf-8", "cp1255", "gb18030"]),
        "delimiter": st.sampled_from([None, " ", "\t", ";", "~"]),
        "first_row_names": st.booleans(),
    },
)


@given(settings=_TABLE_SETTINGS, kind=st.sampled_from(list(TableKind)))
def test_table_settings_survive_a_setup_file(settings, kind):
    """How a table is read and cleaned comes back from a setup file as it was
    set, and a setting that changes nothing is not written."""
    from scanpath_studio.dataio.mapping_document import MappingDocument
    from scanpath_studio.dataio.table_cleaning import missing_codes
    from scanpath_studio.dataio.text_files import text_format

    schema = {"trial": "t", **settings}
    written = MappingDocument.from_schemas({kind.value: schema}).keys_for_setup()
    back = MappingDocument.read(json.loads(json.dumps(written))).tables[kind]
    assert missing_codes(back) == missing_codes(schema)
    assert text_format(back) == text_format(schema)
    assert back.get("drop_repeated_rows", False) == schema.get(
        "drop_repeated_rows", False
    )
    assert None not in back.values() and False not in [
        v for k, v in back.items() if k == "drop_repeated_rows"
    ]


@given(
    rows=st.lists(
        st.tuples(
            st.text("אבגדשabcXYZ'-", min_size=1, max_size=6),
            st.integers(-500, 500),
            st.integers(0, 9),
        ),
        min_size=2,
        max_size=8,
    ),
    sep=st.sampled_from([",", "\t", ";", "|", " "]),
    encoding=st.sampled_from(["utf-8", "cp1255", "utf-16"]),
    header=st.booleans(),
    name=st.sampled_from(["t.csv", "t.txt", "t.dat", "t.tsv"]),
)
def test_a_text_table_reads_back_however_it_is_written(
    rows, sep, encoding, header, name
):
    from scanpath_studio.dataio.data import ReadPlan, read_table
    from scanpath_studio.dataio.text_files import TextFormat

    names = ["word", "x", "n"]
    lines = [names, *rows] if header else rows
    text = "".join(sep.join(map(str, line)) + "\n" for line in lines)
    file = io.BytesIO(text.encode(encoding))
    file.name = name
    columns = names if header else ["column_1", "column_2", "column_3"]
    table = read_table(
        file,
        plan=ReadPlan(verbatim=frozenset(columns[:1])),
        text_format=TextFormat(encoding, sep, header),
    )
    assert list(table.columns) == columns
    assert list(table.itertuples(index=False, name=None)) == rows


@given(
    rows=st.lists(
        st.tuples(
            st.sampled_from(["p1", "p2"]),
            st.integers(1, 3),
            st.sampled_from([-99, 10, 20]),
            st.sampled_from([-99, 150]),
        ),
        min_size=1,
        max_size=12,
    ),
    codes=st.sampled_from([[], [-99], [-99, 10]]),
    drop=st.booleans(),
)
def test_cleaning_a_cleaned_table_changes_nothing(rows, codes, drop):
    from scanpath_studio.dataio.table_cleaning import clean

    frame = pd.DataFrame(rows, columns=["p", "n", "x", "d"]).assign(t="t1")
    schema = {
        "participant": "p",
        "trial": "t",
        "fixation_id": "n",
        "x": "x",
        "duration": "d",
        "missing_codes": codes,
        "drop_repeated_rows": drop,
    }
    once = clean(TableKind.FIXATIONS, frame, schema).frame
    twice = clean(TableKind.FIXATIONS, once, schema).frame
    pd.testing.assert_frame_equal(once, twice)
    assert not once[["n", "x", "d"]].isin(codes).any(axis=None)
    if drop:
        assert not once.duplicated().any()
    else:
        assert len(once) == len(frame)


@given(
    quoted=st.text("ab\"' .~", max_size=6),
    bare=st.text("ab\"'.", max_size=5),
    number=st.integers(0, 99),
    sep=st.sampled_from([" ", "~"]),
)
def test_cells_read_back_whatever_quotes_they_hold(quoted, bare, number, sep):
    """A quote inside a quoted cell is doubled, and one inside a cell written
    without quotes is part of its text."""
    from scanpath_studio.dataio.text_files import _Separator

    written = '"' + quoted.replace('"', '""') + '"'
    line = sep.join([written, "x" + bare, str(number)])
    cells = _Separator(sep).cells(line)
    read = [c[1:-1].replace('""', '"') if c[:1] == '"' else c for c in cells]
    assert read == [quoted, "x" + bare, str(number)]


@settings(deadline=None)
@given(
    name=st.sampled_from(["workspace.RData", "nested.rds", "list.rds"]),
    changes=st.lists(
        st.tuples(st.floats(0, 1, exclude_max=True), st.integers(0, 255)),
        min_size=1,
        max_size=4,
    ),
)
def test_a_damaged_r_file_reads_or_is_refused(name, changes):
    """Whatever bytes an R file holds, it gives tables or an `RDataError`."""
    import gzip

    from scanpath_studio.dataio.data import read_table
    from scanpath_studio.dataio.rda import RDataError

    whole = Path(__file__).parent / "fixtures" / "r" / name
    data = bytearray(gzip.decompress(whole.read_bytes()))
    for where, value in changes:
        data[int(where * len(data))] = value
    file = io.BytesIO(bytes(data))
    file.name = name
    with contextlib.suppress(RDataError):
        assert read_table(file, kind="fixations").columns.is_unique


@settings(deadline=None)
@given(
    sizes=st.lists(st.integers(1, 5), min_size=2, max_size=6),
    span=st.data(),
    seed=st.randoms(use_true_random=False),
)
def test_a_combined_screen_never_moves_the_separate_ones_fixations(sizes, span, seed):
    """However a trial's screens and the rows' file order fall, the separate
    screens are numbered as without the combined one, and the combined screen's
    fixations carry the numbers they have on the screens it shows again."""
    first = span.draw(st.integers(1, len(sizes) - 1), label="first screen")
    last = span.draw(st.integers(first + 1, len(sizes)), label="last screen")
    screens = [index for index, size in enumerate(sizes, 1) for _ in range(size)]
    apart = pd.DataFrame(
        {
            "participant_id": "p1",
            "trial_id": "t1",
            "screen_id": [f"s{index}" for index in screens],
            "screen_index": screens,
            "x": 10.0,
            "y": 10.0,
            "duration_ms": 50.0,
            "timestamp_ms": [100.0 * place for place in range(len(screens))],
            "combined_screen": False,
        }
    )
    shown = apart[apart["screen_index"].between(first, last)]
    again = shown.assign(
        screen_id="all", screen_index=len(sizes) + 1, combined_screen=True
    )
    rows = pd.concat([apart, again], ignore_index=True)
    order = list(rows.index)
    seed.shuffle(order)
    rows = rows.loc[order].reset_index(drop=True)

    schema = data.propose_fixation_schema(rows)
    read = data.normalize(TableKind.FIXATIONS, rows, schema).frame

    on_all = read["screen_id"].eq("all")
    place = read["timestamp_ms"].div(100).add(1).astype("int64")
    assert read.loc[~on_all, "order_in_trial"].tolist() == place[~on_all].tolist()
    assert read.loc[on_all, "order_in_trial"].tolist() == place[on_all].tolist()


@given(
    figure=st.tuples(st.integers(100, 960), st.integers(100, 690)),
    width=st.none() | st.integers(1, 10_000),
    height=st.none() | st.integers(1, 10_000),
    scale=st.sampled_from([1.0, 1.5, 2.0, 3.0]),
)
def test_an_image_has_the_size_asked_for(figure, width, height, scale):
    assume(width is not None or height is not None)
    across, down, drawn = sized_layout(figure, width, height, scale)
    # The figure is never laid out smaller, so its text still fits its boxes.
    assert across >= figure[0] and down >= figure[1]
    # The renderer drops the fraction of a pixel.
    if width is not None:
        assert math.floor(across * drawn) == math.floor(width * scale)
    if height is not None:
        assert math.floor(down * drawn) == math.floor(height * scale)


_WORD = st.tuples(
    st.sampled_from(["t1", "t2", "10"]),
    st.sampled_from(["p", "q", "r"]),
    st.integers(0, 3),
    st.one_of(st.none(), st.integers(0, 900)),
)


@given(
    st.lists(_WORD, min_size=1, max_size=40, unique_by=lambda row: row[:3]),
    st.sampled_from(["mean", "median", "sum"]),
    st.sampled_from([None, "p", "q"]),
)
def test_all_texts_hold_exactly_each_texts_own_words(rows, agg, spaced):
    """Measure vs feature over all texts is each text's own table, stacked:
    readers who saw different words included."""
    from scanpath_studio.analysis import aggregation

    words = pd.DataFrame(
        rows,
        columns=["text_id", "participant_id", "word_id", "total_fixation_duration_ms"],
    ).assign(
        trial_id=lambda t: t["text_id"],
        # One reader's file may pad the words with a space: still the same words.
        text=lambda t: (
            "ab"
            + t["word_id"].astype(str)
            + np.where(t["participant_id"] == spaced, " ", "")
        ),
    )
    measure = aggregation.MEASURES["tfd"]
    pooled = aggregation.pooled_word_measure_vs_feature(
        words, "text_id", measure, "word_letters", agg=agg
    )
    for text in sorted(set(words["text_id"])):
        own = aggregation.word_measure_vs_feature(
            words, "text_id", text, measure, "word_letters", agg=agg
        )
        rows_of_text = pooled.loc[pooled["text_id"] == text].reset_index(drop=True)
        assert rows_of_text["word_id"].tolist() == own["word_id"].tolist()
        assert (
            rows_of_text["word_text"].str.strip().tolist()
            == own["word_text"].str.strip().tolist()
        )
        assert rows_of_text["value"].tolist() == pytest.approx(own["value"].tolist())


#: A gaze on an 800 x 600 screen, to a tenth of a pixel as a replay reads it.
_ON_SCREEN = st.tuples(
    st.integers(0, 8000).map(lambda v: v / 10),
    st.integers(0, 6000).map(lambda v: v / 10),
)


@given(st.lists(_ON_SCREEN, min_size=1, max_size=4))
def test_spotlight_circles_stay_on_the_screen_and_never_overlap(gazes):
    """Each circle keeps to its own side of the line halfway to every other
    gaze, so that no part of the screen is left out twice and shaded again."""
    from itertools import groupby

    from scanpath_studio.figures import replay_frames

    turns = [2 * math.pi * k / 60 for k in range(60)]
    light = {
        "box": [0.0, 0.0, 800.0, 600.0],
        "radius": 60.0,
        "ring": [[math.cos(t), -math.sin(t)] for t in turns],
    }
    shade = replay_frames._shade_around(light, gazes)
    points = zip(shade["x"], shade["y"])
    _box, *rings = [
        list(run) for gap, run in groupby(points, lambda p: p[0] is None) if not gap
    ]
    centers = list(dict.fromkeys(gazes))
    assert len(rings) == len(centers)
    for (cx, cy), ring in zip(centers, rings):
        for x, y in ring:
            assert 0 <= x <= 800 and 0 <= y <= 600
            assert math.hypot(x - cx, y - cy) <= 60.1
            for ox, oy in centers:
                apart = math.hypot(ox - cx, oy - cy)
                if apart:
                    along = ((x - cx) * (ox - cx) + (y - cy) * (oy - cy)) / apart
                    # Points are rounded to a tenth of a pixel.
                    assert along <= apart / 2 + 0.08
