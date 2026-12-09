"""Fuzz tests: every reader of input a user holds fails only the way it says.

A share link, an annotations file, a settings file and an EyeLink recording
come from someone else's machine, a hand edit or a truncated download. Each
reader here is handed arbitrary text, bytes and JSON that is well formed but
the wrong shape, and must either return or raise the error its callers catch
(``ValueError`` and its subclasses, such as ``documents.DocumentError``):
never a ``KeyError``, ``TypeError``, ``IndexError`` or ``RecursionError``
that reaches the user as a traceback or a cryptic message.
"""

from __future__ import annotations

import contextlib
import copy
import inspect
import json
import tempfile
import warnings
from pathlib import Path

import pandas as pd
import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

import scanpath_studio.annotations as annotations_mod
from scanpath_studio import eyelink, presets, saved_view, settings_document, url_state
from scanpath_studio import session_keys as sk
from tests.wire_golden import fake_streamlit, format_dir, format_versions

pytestmark = pytest.mark.usefixtures("experimental_off")

#: Fuzzing reads many inputs per test, and more under the weekly ``thorough``
#: profile; each stays well under a second.
_FUZZ = settings(
    max_examples=max(150, settings.default.max_examples),
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)

#: Deep enough to exhaust the interpreter's recursion limit in `json.loads`.
_DEEP = 100_000


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------
_JSON_LEAF = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    # `json.loads` reads NaN and Infinity, so a file can hold them.
    st.floats(),
    st.text(max_size=12),
)
_JSON = st.recursive(
    _JSON_LEAF,
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=8), inner, max_size=4)
    ),
    max_leaves=16,
)


def _near(*words: str) -> st.SearchStrategy[str]:
    """Text close to what a reader expects: one of ``words`` or a mangled one."""
    return st.one_of(
        st.sampled_from(words),
        st.sampled_from(words).map(str.upper),
        st.tuples(st.sampled_from(words), st.text(max_size=3)).map("".join),
        st.text(max_size=12),
    )


_NUMBER_TEXT = st.one_of(
    st.integers().map(str),
    st.floats().map(repr),
    st.sampled_from(["nan", "-inf", "1e309", "-0", "1_000", "0x10", "", " "]),
)
_LINK_VALUE = st.one_of(
    st.text(max_size=40),
    _NUMBER_TEXT,
    st.lists(_NUMBER_TEXT, min_size=0, max_size=3).map(",".join),
    st.from_regex(r"#[0-9A-Za-z]{0,8}", fullmatch=True),
    _JSON.map(json.dumps),
    st.text(min_size=1, max_size=3).map(lambda s: s * 700),
)


def _captured(name: str, *files: str) -> list:
    """The files of a format's newest captured version, as the golden tests
    hold them: the seeds a fuzz test mangles. A version bumped and not yet
    captured falls back to the one before, and
    `test_wire_golden.test_each_format_s_current_version_is_captured` says
    which capture is missing."""
    version = format_versions()[name]
    while version > 1 and not format_dir(name, version).is_dir():
        version -= 1
    folder = format_dir(name, version)
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for pattern in files
        for path in sorted(folder.glob(pattern))
    ]


@st.composite
def _mangled(draw, documents: list) -> object:
    """One of ``documents`` with a few values, at any depth, replaced by
    arbitrary JSON or left out: every part the reader knows, the wrong shape."""
    document = copy.deepcopy(draw(st.sampled_from(documents)))
    for _ in range(draw(st.integers(1, 4))):
        holder = document
        while isinstance(holder, (dict, list)) and holder:
            key = draw(
                st.sampled_from(
                    sorted(holder) if isinstance(holder, dict) else range(len(holder))
                )
            )
            child = holder[key]
            if isinstance(child, (dict, list)) and child and draw(st.booleans()):
                holder = child
            elif isinstance(holder, dict) and draw(st.booleans()):
                del holder[key]
                break
            else:
                holder[key] = draw(_JSON)
                break
    return document


# ---------------------------------------------------------------------------
# Share links: every param's coercer, and the whole reader
# ---------------------------------------------------------------------------
def _read_link_value(url_key: str, raw: str):
    """What `url_state._apply_url_preset` does with one param's value."""
    state_key, coerce = url_state._URL_PRESETS[url_key]
    if len(raw) > url_state._MAX_LINK_VALUE_CHARS:
        return None
    value = coerce(raw)
    if value is not None and state_key in url_state._CHOICE_STATE_PARSERS:
        value = url_state._CHOICE_STATE_PARSERS[state_key](value)
    return url_state._clamp_url_value(state_key, value)


@_FUZZ
@given(url_key=st.sampled_from(sorted(url_state._URL_PRESETS)), raw=_LINK_VALUE)
def test_every_link_param_reads_or_is_reported(url_key, raw):
    """A link param reads as a value or raises the ``ValueError`` the reader
    turns into its "Ignored the link's invalid …" notice."""
    with contextlib.suppress(ValueError):
        _read_link_value(url_key, raw)


def _single_value_parsers() -> list:
    """Every ``url_state._parse_*`` that reads one link value on its own."""
    return sorted(
        (
            function
            for name, function in vars(url_state).items()
            if name.startswith("_parse_")
            and callable(function)
            and len(inspect.signature(function).parameters) == 1
        ),
        key=lambda function: function.__name__,
    )


@pytest.mark.parametrize(
    "parse", _single_value_parsers(), ids=lambda function: function.__name__
)
@_FUZZ
@given(raw=_LINK_VALUE)
def test_each_link_value_parser_raises_only_value_error(parse, raw):
    with contextlib.suppress(ValueError):
        parse(raw)


def test_the_parsers_fuzzed_one_by_one_are_the_link_readers():
    """A new ``_parse_*`` that takes more than the value is listed here, so it
    is fuzzed through `_URL_PRESETS` or on its own."""
    several = {
        name
        for name, function in vars(url_state).items()
        if name.startswith("_parse_")
        and callable(function)
        and len(inspect.signature(function).parameters) != 1
    }
    assert several == {"_parse_choice", "_parse_pair"}


@_FUZZ
@given(raw=_LINK_VALUE)
def test_a_compare_value_reads_as_a_reading_or_none(raw):
    parsed = url_state.parse_compare_value(raw)
    assert parsed is None or all(isinstance(part, str) and part for part in parsed)


#: Params the link reader reads by a name no `session_keys` constant holds.
_SPELLED_OUT_PARAMS = (
    "screen",
    "view",
    "author",
    "author_text",
    "author_layout",
    "author_events",
    "v",
)


#: Params the link reader handles outside `_URL_PRESETS`: every param
#: `session_keys` names, and those the reader spells out where it reads them.
_OTHER_LINK_PARAMS = tuple(
    sorted(
        {
            value
            for key, value in vars(sk).items()
            if isinstance(value, str)
            and (key.startswith("PARAM_") or key.endswith("_PARAM"))
        }
        | set(_SPELLED_OUT_PARAMS)
    )
)


@_FUZZ
@given(
    query=st.dictionaries(
        st.one_of(
            st.sampled_from(sorted(url_state._URL_PRESETS)),
            st.sampled_from(_OTHER_LINK_PARAMS),
            st.text(max_size=8),
        ),
        _LINK_VALUE,
        max_size=6,
    )
)
@example(query={"author_layout": "[" * _DEEP, "author": "author"})
@example(query={"word_hover_fields_json": "[" * 1999 + "]" * 1999})
def test_opening_any_link_never_raises(query):
    """The whole reader, as a fresh session opening the link: every bad
    param is reported or ignored, none stops the app."""
    with fake_streamlit() as fake:
        fake.query_params = dict(query)
        url_state._apply_url_preset()


# ---------------------------------------------------------------------------
# Annotations files
# ---------------------------------------------------------------------------
_ID = st.one_of(st.text(max_size=6), st.integers(), st.floats(), _JSON_LEAF)
_RECORD = st.fixed_dictionaries(
    {},
    optional={
        "participant_id": _ID,
        "trial_id": _ID,
        "screen_id": _ID,
        "star": st.one_of(st.booleans(), _JSON_LEAF),
        "tags": st.one_of(st.lists(_ID, max_size=3), _JSON),
        "note": st.one_of(st.text(max_size=12), _JSON),
    },
)
_ANNOTATIONS_DOCUMENT = st.one_of(
    _mangled(_captured("annotations", "annotations.json")),
    st.lists(st.one_of(_RECORD, _JSON), max_size=4),
    st.fixed_dictionaries(
        {},
        optional={
            "annotations": st.one_of(st.lists(_RECORD, max_size=4), _JSON),
            "schema": st.one_of(st.integers(-2, 6), _JSON_LEAF),
            "dataset": _JSON_LEAF,
            "kind": _JSON_LEAF,
        },
    ),
    _JSON,
)


def _deserialize(text) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with contextlib.suppress(ValueError):
            annotations_mod.deserialize(text)


@_FUZZ
@given(text=st.one_of(st.text(), st.binary()))
@example(text="[" * _DEEP)
@example(text=b'{"annotations": ' + b"[" * _DEEP)
def test_any_text_or_bytes_read_as_annotations_or_are_refused(text):
    _deserialize(text)


@_FUZZ
@given(document=_ANNOTATIONS_DOCUMENT)
def test_json_of_the_wrong_shape_is_refused_as_annotations(document):
    _deserialize(json.dumps(document))


@_FUZZ
@given(document=_ANNOTATIONS_DOCUMENT)
def test_a_script_s_annotation_records_read_or_are_refused(document):
    """`api.write_annotations` reads a script's records with `record_entries`."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with contextlib.suppress(ValueError):
            annotations_mod.record_entries(document)


# ---------------------------------------------------------------------------
# Settings files: the app's uploader, and the API's and CLI's reader
# ---------------------------------------------------------------------------
#: The settings files Share → Settings file writes now.
_SETTINGS_FILES = _captured("settings", "settings/*.json")
_SETTINGS = _SETTINGS_FILES[0]


def _with_options(**options) -> dict:
    """The captured settings file with some figure options replaced."""
    return {**_SETTINGS, "settings": {**_SETTINGS["settings"], **options}}


_SETTINGS_DOCUMENT = st.one_of(_mangled(_SETTINGS_FILES), _JSON)


@_FUZZ
@given(document=_SETTINGS_DOCUMENT)
def test_a_settings_document_reads_or_is_refused(document):
    with contextlib.suppress(ValueError):
        settings_document.read_document(document)


@_FUZZ
# A string is a file name to `read_view`; the files are fuzzed below.
@given(
    document=_SETTINGS_DOCUMENT.filter(lambda document: not isinstance(document, str))
)
@example(document=_with_options(stimulus_image_scale={}))
@example(document=_with_options(playback_speed=[1]))
def test_the_api_reads_a_settings_file_or_says_what_is_wrong(document):
    """`saved_view.read_view` is how `api.figure_from_settings` and
    ``render --settings`` read a file."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        with contextlib.suppress(ValueError):
            saved_view.read_view(document)


@_FUZZ
@given(data=st.one_of(st.binary(), st.text().map(str.encode)))
@example(data=b"[" * _DEEP)
def test_a_settings_file_on_disk_reads_or_is_refused(data):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "settings.json"
        path.write_bytes(data)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with contextlib.suppress(ValueError):
                saved_view.read_view(path)


_COMBOS = pd.DataFrame({"participant_id": ["p1"], "trial_id": ["t1"]})
_FIXATIONS = _COMBOS.assign(x=1.0, y=2.0, duration_ms=100.0)


@_FUZZ
@given(document=_SETTINGS_DOCUMENT.filter(lambda d: isinstance(d, dict)))
@example(document=_with_options(fixation_symbol=[]))
@example(document=_with_options(marker_size_scale=[]))
@example(
    document=_with_options(
        fixation_flags={"long": {"mode": "Highlight", "symbol": ["x"]}}
    )
)
def test_the_uploader_restores_a_settings_file_or_says_what_is_wrong(document):
    """`url_state._restore_plot_config` is what Share → Settings file's
    uploader runs; a ``ValueError`` is its message to the user."""
    with fake_streamlit():
        with contextlib.suppress(ValueError):
            url_state._restore_plot_config(document, _COMBOS, _FIXATIONS)


#: Wrong-shaped values a hand edit or another tool leaves in a settings file.
_BAD_VALUES = ([], {}, [1], {"a": 1}, None, float("inf"), "x", "1e999")


def _paths(node: object, prefix: tuple = ()) -> list[tuple]:
    """Every key and index path in a JSON document, leaves and branches."""
    items = (
        node.items()
        if isinstance(node, dict)
        else enumerate(node)
        if isinstance(node, list)
        else ()
    )
    paths = []
    for key, child in items:
        paths.append((*prefix, key))
        paths += _paths(child, (*prefix, key))
    return paths


def _replaced(document: object, path: tuple, value: object) -> object:
    document = copy.deepcopy(document)
    holder = document
    for key in path[:-1]:
        holder = holder[key]
    holder[path[-1]] = value
    return document


@pytest.mark.parametrize("bad", _BAD_VALUES, ids=repr)
def test_every_setting_holding_a_wrong_shaped_value_is_skipped_or_refused(bad):
    """Each value of each captured settings file, replaced in turn by ``bad``:
    the app's uploader and the API's reader still skip that one or refuse the
    file. Random mangling rarely reaches a value four levels down; this
    reaches every one."""
    failures = []
    for document in _SETTINGS_FILES:
        for path in _paths(document):
            mangled = _replaced(document, path, bad)
            for reader in (_restore, saved_view.read_view):
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", UserWarning)
                        reader(mangled)
                except ValueError:
                    pass
                except Exception as exc:
                    failures.append(f"{reader.__name__} {path}: {exc!r}")
    assert not failures, "\n".join(failures[:20])


def _restore(document: object) -> None:
    with fake_streamlit():
        url_state._restore_plot_config(document, _COMBOS, _FIXATIONS)


# ---------------------------------------------------------------------------
# Designs files (My presets → Import)
# ---------------------------------------------------------------------------
@_FUZZ
@given(document=st.one_of(_mangled(_captured("designs", "designs.json")), _JSON))
def test_a_designs_file_reads_or_is_refused(document):
    with contextlib.suppress(ValueError):
        presets.designs_from_json(json.dumps(document))


def test_a_designs_file_nested_too_deeply_is_refused():
    with pytest.raises(ValueError, match="nested too deeply"):
        presets.designs_from_json("[" * _DEEP + "]" * _DEEP)


# ---------------------------------------------------------------------------
# EyeLink ASC files
# ---------------------------------------------------------------------------
_ASC_TAGS = ("EFIX", "SFIX", "START", "END", "PUPIL", "MSG", "ESACC", "EBLINK")
_ASC_TOKEN = st.one_of(
    st.sampled_from(["L", "R", "LEFT", "RIGHT", "SAMPLES", "EVENTS", ".", "-"]),
    st.integers(-5, 10_000).map(str),
    st.floats().map(repr),
    st.text(alphabet=st.characters(exclude_characters="\n\r"), max_size=6),
)
_ASC_LINE = st.one_of(
    st.tuples(st.sampled_from(_ASC_TAGS), st.lists(_ASC_TOKEN, max_size=7)).map(
        lambda parts: " ".join([parts[0], *parts[1]]) + "\n"
    ),
    st.text(alphabet=st.characters(exclude_characters="\n\r"), max_size=30).map(
        lambda line: line + "\n"
    ),
)


@_FUZZ
@given(lines=st.lists(_ASC_LINE, max_size=12))
@example(lines=["EFIX\n"])
@example(lines=["START\n"])
@example(lines=["END\n"])
@example(lines=["START 100 LEFT SAMPLES EVENTS\n", "EFIX L 100\n", "END 200\n"])
def test_an_asc_line_reads_or_is_reported(lines):
    """`eyelink._scan_lines` reads the lines pymovements does not keep; a
    line it cannot read raises a ``ValueError`` that names it, which the
    import reports for that session."""
    with contextlib.suppress(ValueError):
        eyelink._scan_lines(lines)


@_FUZZ
@given(
    data=st.one_of(
        st.binary(max_size=200),
        st.lists(
            st.one_of(
                st.binary(max_size=12),
                st.sampled_from(
                    [b"MSG 10 ", b"!V LONGMS_ST_1 ", b"!V LONGMS_CONT_1 ", b"\n", b"\r"]
                ),
            ),
            max_size=12,
        ).map(b"".join),
    ),
    samples=st.booleans(),
)
def test_any_bytes_split_into_asc_lines(data, samples):
    """The byte-level reader decodes any file into lines, each ending in a
    newline, whatever its encoding or its long messages."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "recording.asc"
        path.write_bytes(data)
        lines = eyelink._asc_lines(path, samples=samples)
    assert all(line.endswith("\n") for line in lines)
