"""Pytest configuration and fixtures for scanpath visualization tests."""

import json
import os
import shutil
import subprocess
import zlib
from pathlib import Path

import pandas as pd
import pytest
from hypothesis import settings
from streamlit.testing.v1 import AppTest

from scanpath_studio.dataio import metadata as md
from scanpath_studio.dataio.data import (
    propose_fixation_schema,
    propose_raw_gaze_schema,
    propose_word_schema,
    validate_fixation_schema,
    validate_raw_gaze_schema,
    validate_word_schema,
)
from scanpath_studio.figures.export import (
    ExportOptions,
    ExportPlan,
    count_export,
    plan_from_counts,
    scoped_trials,
)
from scanpath_studio.shared.constants import VIEW_DATA
from scanpath_studio.ui import tabs
from tests.synthetic_data import make_synthetic_fixations, make_synthetic_words

#: Absolute path to the app entry point driven by ``AppTest.from_file``.
#: ``from_file`` resolves a *relative* script path against the file that calls
#: it, not the process CWD, so ``"streamlit_app.py"`` would look for
#: ``tests/streamlit_app.py``. Always pass this constant.
APP_SCRIPT = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")

#: ``k/n``: run only the k-th of n disjoint shares of the suite, so CI can
#: split one run over n machines. Each test goes to the share its node id hashes
#: to, the same in every process (xdist workers collect independently), and
#: the n shares together are the whole suite.
SHARD_ENV = "SCANPATH_TEST_SHARD"


def shard_of(nodeid: str, total: int) -> int:
    """The 1-based share of ``total`` that the test ``nodeid`` belongs to."""
    return zlib.crc32(nodeid.encode("utf-8")) % total + 1


# Every property test runs without a per-example deadline: under
# `pytest -n logical` on a busy machine a pandas call can take longer than
# Hypothesis' 200 ms default, and a test that fails on timing alone would teach
# a rerun, not a fix. A failure prints the blob that replays its example
# (`@reproduce_failure`). On CI the profile builds on Hypothesis' own `ci`
# one, which draws the same examples on every run; the weekly run
# (`HYPOTHESIS_PROFILE=thorough`) draws fresh ones instead, five times as many
# for every test that does not set its own count.
settings.register_profile("scanpath", deadline=None, print_blob=True)
settings.register_profile(
    "thorough",
    parent=settings.get_profile("scanpath"),
    max_examples=500,
    derandomize=False,
)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "scanpath"))


def pytest_collection_modifyitems(config, items):
    spec = os.environ.get(SHARD_ENV)
    if not spec:
        return
    usage = f"{SHARD_ENV}={spec}: expected k/n with 1 <= k <= n"
    try:
        index, total = (int(part) for part in spec.split("/"))
    except ValueError:
        raise pytest.UsageError(usage) from None
    if not 1 <= index <= total:
        raise pytest.UsageError(usage)
    kept = [item for item in items if shard_of(item.nodeid, total) == index]
    config.hook.pytest_deselected(
        items=[item for item in items if shard_of(item.nodeid, total) != index]
    )
    items[:] = kept


@pytest.fixture(autouse=True, scope="session")
def _experimental_features_on():
    """Run the suite with the experimental features **exposed**.

    The features behind ``SCANPATH_EXPERIMENTAL`` (vertical drift correction,
    NLD similarity scoring, the app's computed measures and others) are hidden
    by default, but they still work and are still covered —
    hiding them must not quietly delete their test coverage. So the whole suite
    runs with ``SCANPATH_EXPERIMENTAL=1``, and the tests that assert the *hidden*
    build (``tests/test_experimental_gate.py``) unset it themselves. Every gate
    reads the env var at call time, which is what makes that work.
    """
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SCANPATH_EXPERIMENTAL", "1")
        yield


@pytest.fixture(autouse=True, scope="session")
def _local_filesystem_on():
    """Run the suite as a local install sees it: the path box, picker and ⬇ on.

    Unset, the gate follows the server's bind address, and an AppTest's
    ``server.address`` is unset — every interface, which reads as a shared
    deployment — so without this every Data-page test would see the hosted
    build. The gate's own tests (``tests/test_deployment_gate.py``) unset it.
    """
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("SCANPATH_LOCAL_FS", "1")
        yield


@pytest.fixture(autouse=True)
def _advanced_ui_mode(monkeypatch):
    """Boot every ``AppTest`` in Full mode, the full interface.

    Most tests drive controls that Essentials mode hides, so each app starts with
    ``?ui=full``. A test that sets ``at.query_params["ui"]`` itself after
    ``from_file`` overrides it.
    """
    from_file = AppTest.from_file.__func__

    def pinned(cls, *args, **kwargs):
        at = from_file(cls, *args, **kwargs)
        at.query_params["ui"] = "full"
        return at

    monkeypatch.setattr(AppTest, "from_file", classmethod(pinned))


@pytest.fixture(autouse=True)
def _empty_saved_work(monkeypatch, tmp_path_factory):
    """Point the saved-work folder (`persistence.state_directory`) at an empty
    one of each test's own.

    Unset, it is the developer's real cache, and code that reads it without a
    session to restore reads that: a settings file or a bundle naming a
    built-in source checks whether one of the user's own datasets has that
    name (`constants.builtin_token`). A dataset the developer saved as
    "Sample data" would then change what the test sees. A test that sets the
    variable itself overrides this one; a folder apart from ``tmp_path``
    leaves that one as empty as the test expects it.
    """
    from scanpath_studio.dataio.persistence import STATE_DIR_ENV_VAR

    monkeypatch.setenv(STATE_DIR_ENV_VAR, str(tmp_path_factory.mktemp("saved-work")))


@pytest.fixture(autouse=True)
def _bare_session_state_cleared():
    """Clear the session state a test leaves when it calls the app's code
    with no app running.

    Streamlit keeps that state for the whole process, and an ``AppTest`` runs
    some of its app's code on the test's own thread, where it reads that
    state: a selectbox's ``format_func`` as it reads back the chosen option.
    A dataset name one test typed would rename the dataset in another's
    picker.
    """
    from streamlit.runtime.state import SessionStateProxy

    yield
    # Through a proxy of its own: a test that replaced ``st.session_state``
    # with a dict has it replaced still, until its monkeypatch is undone.
    SessionStateProxy().clear()


@pytest.fixture
def experimental_off(monkeypatch):
    """Force the experimental features **hidden**, as a default build sees them."""
    monkeypatch.delenv("SCANPATH_EXPERIMENTAL", raising=False)


@pytest.fixture(autouse=True, scope="session")
def _plain_text_cli_output():
    """Pin CLI/argparse output to uncoloured text for the whole run.

    Python 3.14's argparse colourises ``--help``, and `_colorize.can_colorize`
    honours ``FORCE_COLOR`` / ``PYTHON_COLORS`` *before* it looks at whether the
    stream is a terminal. Agent harnesses, CI wrappers and some shells export
    those, so a developer with one set would see the help-text assertions in
    ``tests/test_cli_drift.py`` fail on ANSI escapes that CI never emits — a
    failure about the environment, not the code. ``NO_COLOR`` wins over both,
    and also covers a ``pytest -s`` run where stdout really is a tty.
    """
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("FORCE_COLOR", raising=False)
        mp.delenv("PYTHON_COLORS", raising=False)
        mp.setenv("NO_COLOR", "1")
        yield


@pytest.fixture
def synthetic_words_df():
    """Normalized words for the fully-specified synthetic trial.

    See ``tests/synthetic_data.py`` for the layout and the hand-traced
    ``EXPECTED`` measure values.
    """
    return make_synthetic_words()


@pytest.fixture
def synthetic_fixations_df():
    """Normalized fixations for the synthetic trial (word_id left NaN)."""
    return make_synthetic_fixations()


@pytest.fixture
def sample_words_df():
    """Create a sample Words table dataframe for testing."""
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1", "p2", "p2"],
            "trial_id": ["t1", "t1", "t1", "t1", "t1"],
            "word_id": [1, 2, 3, 1, 2],
            "IA_LEFT": [100, 200, 300, 100, 200],
            "IA_RIGHT": [150, 250, 350, 150, 250],
            "IA_TOP": [50, 50, 50, 50, 50],
            "IA_BOTTOM": [100, 100, 100, 100, 100],
            "IA_LABEL": ["word1", "word2", "word3", "word1", "word2"],
            "paragraph_id": ["para1", "para1", "para1", "para1", "para1"],
        }
    )


@pytest.fixture
def sample_raw_gaze_df():
    """Create a sample raw gaze dataframe for testing."""
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1", "p1", "p1"],
            "trial_id": ["t1", "t1", "t1", "t1", "t1"],
            "x": [120, 125, 130, 220, 225],
            "y": [70, 75, 80, 70, 75],
            "timestamp": [0, 1, 2, 3, 4],
        }
    )


@pytest.fixture
def normalized_words_df():
    """Create a normalized words dataframe for testing."""
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1"],
            "trial_id": ["t1", "t1", "t1"],
            "word_id": [1, 2, 3],
            "x": [100, 200, 300],
            "y": [50, 50, 50],
            "width": [50, 50, 50],
            "height": [50, 50, 50],
            "text": ["word1", "word2", "word3"],
            "text_id": ["para1", "para1", "para1"],
            "line_idx": [1, 1, 1],
        }
    )


@pytest.fixture
def normalized_fixations_df():
    """Create a normalized fixations dataframe for testing."""
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1", "p1"],
            "trial_id": ["t1", "t1", "t1"],
            "x": [125, 225, 325],
            "y": [75, 75, 75],
            "duration_ms": [200, 250, 180],
            "timestamp_ms": [0, 200, 450],
            "word_id": [1, 2, 3],
            "order_in_trial": [1, 2, 3],
            "pass_index": [1, 1, 1],
            "saccade_type": ["RIGHT", "RIGHT", "LEFT"],
            "eye": ["Both", "Both", "Both"],
            "noise_flag": [False, False, False],
        }
    )


#: A text of the bundled demo whose Feedback screen, not only its Answers,
#: differs by reader: l37_273 saw INCORRECT, l7_183 CORRECT.
DEMO_TEXT = "2_1_3_Adv"


def demo_text_slice(
    words: pd.DataFrame, fixations: pd.DataFrame, text: str = DEMO_TEXT
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Both readers' readings of one demo text, every screen of each.

    For a check that runs a whole-dataset step (``analyze``, the derived
    tables) and needs two readers and several screens, not all 36 readings:
    every table those steps write still has rows. Takes the frames
    ``load_sample_data`` returns, in either naming.
    """
    key = "unique_trial_id" if "unique_trial_id" in fixations else "trial_id"
    trials = fixations.loc[
        fixations[key].astype(str).str.endswith(f"_{text}"), key
    ].unique()
    assert len(trials) == 2, trials
    return words[words[key].isin(trials)], fixations[fixations[key].isin(trials)]


def infer_word_schema(words: pd.DataFrame) -> dict | None:
    """The Words mapping the app auto-detects from ``words``, or ``None`` when
    that mapping fails validation."""
    schema = propose_word_schema(words)
    return None if validate_word_schema(schema) else schema


def infer_fixation_schema(fixations: pd.DataFrame) -> dict | None:
    """The fixations mapping the app auto-detects from ``fixations``, or
    ``None`` when that mapping fails validation."""
    schema = propose_fixation_schema(fixations)
    return None if validate_fixation_schema(schema) else schema


def infer_raw_gaze_schema(raw_gaze: pd.DataFrame) -> dict | None:
    """The raw gaze mapping the app auto-detects from ``raw_gaze``, or ``None``
    when that mapping fails validation."""
    schema = propose_raw_gaze_schema(raw_gaze)
    return None if validate_raw_gaze_schema(schema) else schema


def is_restored(session, grain: str) -> bool:
    """Whether ``grain``'s attached metadata table came back with no uploaded
    file behind it (`metadata.mark_restored`). The membership form works on
    ``AppTest.session_state`` as well as on a dict."""
    file_key = md.Grain(grain).file_key
    return file_key in session and session[file_key] == md.RESTORED_FILE_SIGNATURE


def plan_export(
    combos: pd.DataFrame,
    words: pd.DataFrame,
    fixations: pd.DataFrame,
    options: ExportOptions,
    raw_gaze: pd.DataFrame | None = None,
) -> ExportPlan:
    """The trials, screens and files the line above Build export promises for
    ``options``, from the steps the export panel takes: scope, count, plan."""
    scoped = scoped_trials(combos, options.scope)
    trials, units = count_export(scoped, words, fixations, raw_gaze, options.screens)
    return plan_from_counts(trials, units, options)


#: Labels of the Scanpath view's per-trial subtabs, and the session key that
#: selects one. The expensive panels render only when their tab is open
#: (`st.tabs(key=…)` + `tab.open`), so a test that wants Export must open it
#: first, exactly as a user does.
#: Re-exported from ``tabs`` rather than repeated, since the set is conditional
#: (📐 Line assignment is offered only while drift correction is).
SUBTAB_KEY = "single_subtab"
SUBTAB_ANNOTATIONS = tabs.SUBTAB_ANNOTATIONS
SUBTAB_COMPARISONS = tabs.SUBTAB_COMPARISONS
SUBTAB_LINE_ASSIGNMENT = tabs.SUBTAB_LINE_ASSIGNMENT
SUBTAB_EXPORT = tabs.SUBTAB_EXPORT
SUBTAB_SHARE = tabs.SUBTAB_SHARE

#: 🔎 Data Inspection is not a subtab of the Scanpath view — its content is
#: part of the 🗂️ **Data** page, a top-level view. Reaching it is a nav switch,
#: not a tab click.
NAV_KEY = "main_nav"
NAV_MIRROR_KEY = "_nav_mirrored"


def saved_keys() -> frozenset[str]:
    """Every key a user gets back: a share link, a settings file, the recovery
    cache, a link's seeded selection, or a pinned viz default."""
    from scanpath_studio.dataio import persistence
    from scanpath_studio.shared import session_keys
    from scanpath_studio.ui import controls

    return (
        session_keys.LINK_STATE_KEYS
        | session_keys.SETTINGS_FILE_STATE_KEYS
        | persistence._SESSION_KEYS
        | session_keys.URL_SEEDED_STATE_KEYS
        | set(controls._VIZ_WIDGET_DEFAULTS)
        | {"global_marker_size_range"}
    ) - {
        "global_stimulus_image_upload"
    }  # The file picker supplies a separately stored image.


def editor_owners(at) -> dict[str, str]:
    """Map live editor widget keys to the settings changed by those widgets."""
    if "_active_model_widgets" not in at.session_state:
        return {}
    return {
        slot.key: model_key
        for menu in at.session_state["_active_model_widgets"].values()
        for (model_key, _view), slot in menu.items()
    }


def rendered_keys(at, widgets) -> set[str]:
    """Model and native control names present in one group of rendered widgets."""
    owners = editor_owners(at)
    return {owners.get(widget.key, widget.key) for widget in widgets if widget.key}


def editor_key(at, model_key: str, view: str = "") -> str:
    """Find the physical control currently editing this setting or range endpoint."""
    (slot,) = [
        menu[(model_key, view)]
        for menu in at.session_state["_active_model_widgets"].values()
        if (model_key, view) in menu
    ]
    return slot.key


def widget_named(widgets, label: str):
    """Find one rendered control by its accessible label, including its current editor slot."""
    (widget,) = [widget for widget in widgets if widget.label == label]
    return widget


def pin_view(at, view: str) -> None:
    """Ask for ``view`` on the *next* run, without running.

    Clearing ``menu._MIRROR_KEY`` alongside the request is what makes this work
    twice. ``render_nav`` honours a ``main_nav`` request only when it differs
    from what it last mirrored — the check that stops a nav *click* reading as
    "go back" — so without the clear, a second ``main_nav = Data`` on an app
    already showing Data is ignored and the assertions land on another page.

    ``AppTest`` remembers the page a run finished on, the way a browser's URL
    does, and a ``st.switch_page`` inside a run does not move it. So the remembered page is dropped too, and the run starts on
    the default page, from which ``render_nav`` switches to the request.
    """
    at.session_state[NAV_KEY] = view
    at.session_state[NAV_MIRROR_KEY] = None
    # A test that goes straight to a view skips the first-visit invitation.
    if "tour_seen" not in at.session_state:
        at.session_state["tour_seen"] = True
    if hasattr(at, "_finished_page_script_hash"):
        at._finished_page_script_hash = ""
        at._page_hash = ""


def pin_data_view(at, *, section: str | None = None) -> None:
    """Open Data Management, optionally selecting a workspace tab."""
    from scanpath_studio.shared.constants import (
        DATA_WORKSPACE_KEY,
        DATA_WORKSPACE_REQUEST,
    )

    pin_view(at, VIEW_DATA)
    # AppTest does not echo the browser's selected native tab on the next run.
    if (
        section is None
        and DATA_WORKSPACE_REQUEST not in at.session_state
        and DATA_WORKSPACE_KEY in at.session_state
    ):
        section = at.session_state[DATA_WORKSPACE_KEY]
    if section is not None:
        at.session_state[DATA_WORKSPACE_REQUEST] = section


def page_nodes(node, around: tuple = ()):
    """Every element and block under ``node`` in screen order, each as
    ``(node, around)``: the blocks it sits in, outermost first.

    Pass ``at._tree`` for the whole page. A keyed container's node carries
    its key, which is how a test finds the parts of a layout that ``AppTest``
    has no accessor for.
    """
    children = getattr(node, "children", None) or {}
    for index in sorted(children):
        child = children[index]
        yield child, around
        yield from page_nodes(child, (*around, child))


def find_keyed(at, key: str):
    """The one node keyed ``key`` on the page, with the blocks around it."""

    def matches(physical):
        return [
            (node, around)
            for node, around in page_nodes(at._tree)
            if getattr(node, "key", None) == physical
        ]

    found = matches(key) or matches(editor_key(at, key))
    assert len(found) == 1, f"{key!r} is drawn {len(found)} times"
    return found[0]


def keys_around(at, key: str) -> list[str]:
    """The keys of the keyed containers around the node keyed ``key``,
    outermost first."""
    _node, around = find_keyed(at, key)
    return [k for block in around if (k := getattr(block, "key", None))]


def keys_in_screen_order(node) -> list[str]:
    """The key of every keyed node under ``node``, in screen order."""
    return [k for child, _ in page_nodes(node) if (k := getattr(child, "key", None))]


def iframe_sources(node) -> list[str]:
    """The document of every ``st.iframe`` under ``node``, in screen order."""
    return [
        child.proto.srcdoc
        for child, _ in page_nodes(node)
        if getattr(child, "type", None) == "iframe"
    ]


NODE = shutil.which("node")
#: For a test that runs a browser script under node (`run_node`).
needs_node = pytest.mark.skipif(NODE is None, reason="needs node to run the script")


def run_node(tmp_path: Path, source: str):
    """Run the JavaScript ``source`` under node; what it printed, read as JSON.

    A page script runs against stand-in ``document`` / ``window`` globals the
    test defines ahead of it in ``source``.
    """
    path = tmp_path / "harness.js"
    path.write_text(source, encoding="utf-8")
    out = subprocess.run(
        [str(NODE), str(path)],
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    return json.loads(out.stdout)


def picked_trial_id(value) -> str | None:
    """The trial id in the trial picker's value (``single_trial_id``), which
    names a reading — participant and trial."""
    from scanpath_studio.dataio.readings import split_reading_key

    return split_reading_key(value)[1]


def picker_trial_id(option: str) -> str:
    """The trial id behind a trial-picker option, as ``AppTest`` shows it.

    The picker displays an id part by part, and ``AppTest`` exposes only the
    displayed text — so rejoin the parts with ``_``. An id that did not split
    is shown as it is. The demo's ids carry no reading part, so nothing the
    display leaves out needs putting back.
    """
    # The annotation badges (★) follow the trial id; strip them first.
    shown = str(option).removesuffix(" ★").strip()
    return "_".join(shown.split(" · "))


def armed_dialog(at):
    """The dialog ``at``'s session has armed (``dialogs.OPEN_DIALOG_KEY``), or
    ``None``. A membership test first: AppTest's state proxy has no ``.get``."""
    from scanpath_studio.ui import dialogs

    key = dialogs.OPEN_DIALOG_KEY
    return at.session_state[key] if key in at.session_state else None


def arm_debug_dialog(at) -> None:
    """Ask for the Debug drawer on the *next* full run.

    A full ``at.run()`` replays the whole script, which pops the request flag,
    so call it before each one that should find the drawer open. Not before an
    interaction with a widget inside the drawer: that reruns only the drawer, as
    in a browser, and re-arming it there would hide an app that lets the drawer
    close.
    """
    from scanpath_studio.ui import dialogs

    at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.Debug()


def open_data_view(at, timeout: int = 60):
    """Switch to the 🗂️ Data page and rerun, so its body renders."""
    pin_data_view(at)
    return at.run(timeout=timeout)


def open_dataset_editor(at, timeout: int = 60):
    """Open ✏️ Edit dataset on the open dataset's row, as a user does.

    A built-in source's column-mapping panels are drawn only while it is
    open; on every other run their picks are read from session state."""
    from scanpath_studio.ui.app import _dataset_row_slug

    pin_data_view(at, section="Dataset library")
    at.run(timeout=timeout)
    token = str(at.session_state["data_source_choice"])
    at.button(key=f"dataset_row_edit_{_dataset_row_slug(token)}").click()
    pin_data_view(at)
    return at.run(timeout=timeout)


def edit_builtin_mapping(at, picks: dict, timeout: int = 60):
    """Change a built-in source's column mapping the way a user does.

    Opens ✏️ Edit dataset, sets each ``{widget key: value}`` in its panels and
    presses ✅ Save changes — until then the panels are a draft and the
    dataset keeps its mapping."""
    open_dataset_editor(at, timeout=timeout)
    for key, value in picks.items():
        physical = editor_key(at, key)
        widget = next(
            (
                w
                for group in (at.selectbox, at.multiselect, at.radio)
                for w in group
                if w.key == physical
            ),
            None,
        )
        assert widget is not None, f"no mapping widget {key!r} in the editor"
        widget.set_value(value)
    pin_data_view(at)
    at.run(timeout=timeout)
    at.button(key="builtin_mapping_save").click()
    pin_data_view(at)
    return at.run(timeout=timeout)


def answer_setup_step(at, *, screen=None, geometry=None, text=None):
    """Answer the add-dataset wizard's Recording-setup step.

    ``Add dataset`` is gated on all three groups being answered — deliberately,
    so an uploaded dataset can never inherit a silent 2560x1440 / 597 mm / 16 px
    guess. Every AppTest that finalizes an upload therefore has to say how it
    knows its setup, exactly as a user does. The defaults here take the named
    defaults (provenance ``assumed``), which is the cheapest honest answer.

    Does **not** rerun — set the keys, then run, so a caller can batch this with
    its own session-state writes on the same pass.
    """
    from scanpath_studio.ui.wizard import (
        _GEOM_DEFAULT,
        _SCREEN_DEFAULT,
        _SETUP_MODE_KEYS,
        _TEXT_DEFAULT,
    )

    at.session_state[_SETUP_MODE_KEYS["screen"]] = screen or _SCREEN_DEFAULT
    at.session_state[_SETUP_MODE_KEYS["geometry"]] = geometry or _GEOM_DEFAULT
    at.session_state[_SETUP_MODE_KEYS["text"]] = text or _TEXT_DEFAULT
    return at


def page_shows(text: str, html: str) -> bool:
    """``text`` is in the page, raw or as Plotly's JSON escapes it.

    Plotly writes non-ASCII as ``\\u00d7`` unless ``orjson`` is installed,
    and nothing in ``[test]`` installs it.
    """
    return text in html or json.dumps(text)[1:-1] in html


def empty_corpus_folders(monkeypatch, tmp_path) -> None:
    """Point every public corpus' default folder at one that isn't there, so
    no test reads what this machine has downloaded."""
    from scanpath_studio.ui import dataset_registry

    monkeypatch.setattr(
        dataset_registry,
        "_corpus_default_dir",
        lambda corpus, dataset: str(tmp_path / corpus.key),
    )


@pytest.fixture
def minimal_combos():
    """One reader's two trials, with the frames and settings below."""
    return pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t2"],
            "text_id": ["para1", "para2"],
        }
    )


@pytest.fixture
def minimal_words():
    return pd.DataFrame(
        {
            "participant_id": ["p1"] * 4,
            "trial_id": ["t1", "t1", "t2", "t2"],
            "text_id": ["para1", "para1", "para2", "para2"],
            "word_id": [1, 2, 1, 2],
            "text": ["the", "cat", "the", "dog"],
            "line_idx": [1, 1, 1, 1],
            "x": [100, 200, 100, 200],
            "y": [50, 50, 50, 50],
            "width": [80, 80, 80, 80],
            "height": [40, 40, 40, 40],
        }
    )


@pytest.fixture
def minimal_fixations():
    return pd.DataFrame(
        {
            "participant_id": ["p1"] * 4,
            "trial_id": ["t1", "t1", "t2", "t2"],
            "text_id": ["para1", "para1", "para2", "para2"],
            "x": [140, 240, 140, 240],
            "y": [70, 70, 70, 70],
            "duration_ms": [200, 250, 220, 230],
            "timestamp_ms": [0, 200, 0, 220],
            "order_in_trial": [1, 2, 1, 2],
        }
    )


@pytest.fixture
def base_settings():
    return dict(
        show_word_boxes=True,
        show_text=False,
        show_fixations=True,
        show_fixation_index=False,
        show_saccades=True,
        show_heatmap=False,
        color_by="duration_ms",
        heatmap_metric=None,
        marker_size_range=(8, 24),
        fixation_index_font_size=10,
        fixation_index_font_color="#111111",
        show_fixation_colorbar=False,
        show_heatmap_colorbar=False,
        fixation_color_range=None,
        heatmap_color_range=None,
        fixation_colorscale="Blues",
        heatmap_colorscale="Oranges",
    )
