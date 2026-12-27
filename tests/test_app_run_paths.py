"""Every way one app run can end, on each view, the way the app draws it.

A run loads the open dataset, filters it and draws a view, and it can stop
early on the way: no dataset open, the add-dataset wizard owning the page, a
hand-drawn scanpath being authored, a column mapping that does not load, or a
filter that leaves no trials. Each case drives the app into one of those, or
through a link, and asserts what that path draws. With ``SCANPATH_SNAPSHOT``
set, each case writes its rendered tree (`tests/element_tree.py`), so a change
that only moves code in `app._AppRun` can be checked against main's. Run both
checkouts serially (``-p no:xdist``).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from scanpath_studio.shared.constants import (
    AUTHOR_CHOICE,
    MANUAL_SAMPLE_CHOICE,
    NO_DATASET_CHOICE,
    VIEW_CORPUS,
    VIEW_DATA,
    VIEW_SCANPATH,
)
from scanpath_studio.ui.app import DATASET_TASK_KEY
from scanpath_studio.ui.empty_start import OPEN_EMPTY_ENV
from tests.conftest import (
    APP_SCRIPT,
    edit_builtin_mapping,
    editor_key,
    open_dataset_editor,
    pin_data_view,
    pin_view,
)
from tests.element_tree import snapshot, write_snapshot

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

SYNTHETIC_SOURCE = "Synthetic test trial"
TIMEOUT = 180


def _ok(at: AppTest) -> AppTest:
    assert not at.exception, at.exception
    return at


def _boot(source: str | None = None, **query: str) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=TIMEOUT)
    for key, value in query.items():
        at.query_params[key] = value
    if source is not None:
        at.session_state["data_source_choice"] = source
    return _ok(at.run())


def _on(at: AppTest, view: str) -> AppTest:
    if view == VIEW_DATA:
        pin_data_view(at, section="Current dataset")
    else:
        pin_view(at, view)
    return _ok(at.run())


def _texts(at: AppTest) -> str:
    parts = [*at.info, *at.warning, *at.markdown, *at.caption, *at.error]
    return " ".join(str(p.value) for p in parts)


def _keys(at: AppTest) -> set[str]:
    return {w.key for w in at.button if w.key}


def _rail_drawn(at: AppTest) -> bool:
    """The Scanpath view's rail, the sign that a trial's view was drawn."""
    return "Layers" in {tab.label for tab in at.tabs}


# --- Each path ---------------------------------------------------------------


def _empty(view: str) -> Callable[[AppTest | None], AppTest]:
    def steps(_: AppTest | None) -> AppTest:
        at = _boot()
        assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
        return _on(at, view)

    return steps


def _wizard(_: AppTest | None) -> AppTest:
    at = _on(_boot(), VIEW_DATA)
    at.button(key="add_data_btn").click()
    at = _ok(at.run())
    assert at.session_state["_show_upload_wizard"] is True
    return at


def _wizard_left(_: AppTest | None) -> AppTest:
    """The wizard keeps the page when the nav goes elsewhere, and asks."""
    return _on(_wizard(None), VIEW_SCANPATH)


def _source_on(source: str, view: str) -> Callable[[AppTest | None], AppTest]:
    def steps(_: AppTest | None) -> AppTest:
        return _on(_boot(source), view)

    return steps


def _no_trials_left(view: str) -> Callable[[AppTest | None], AppTest]:
    """Favorites only with nothing starred empties the synthetic trial's pool."""

    def steps(_: AppTest | None) -> AppTest:
        at = _boot(SYNTHETIC_SOURCE)
        at.checkbox(key=editor_key(at, "filter_favorites")).check()
        at = _ok(at.run())
        return _on(at, view)

    return steps


def _task_help(base: Callable[[AppTest | None], AppTest], view: str):
    def steps(_: AppTest | None) -> AppTest:
        at = base(None)
        at.session_state["tutorial_active"] = True
        return _on(at, view)

    return steps


def _broken_mapping(view: str) -> Callable[[AppTest | None], AppTest]:
    """The fixations' screens named by a column the words' screens don't match."""

    def steps(_: AppTest | None) -> AppTest:
        at = _boot()
        edit_builtin_mapping(at, {"col_map_fix_screen_id": "TRIAL_INDEX"}, TIMEOUT)
        return _on(at, view)

    return steps


def _broken_mapping_editor(_: AppTest | None) -> AppTest:
    at = _broken_mapping(VIEW_SCANPATH)(None)
    return _ok(open_dataset_editor(at, timeout=TIMEOUT))


def _link(**query: str) -> Callable[[AppTest | None], AppTest]:
    def steps(_: AppTest | None) -> AppTest:
        return _boot(**query)

    return steps


# --- What each path draws ----------------------------------------------------


def _says(fragment: str) -> Callable[[AppTest], None]:
    def check(at: AppTest) -> None:
        assert fragment in _texts(at), _texts(at)

    return check


def _draws_no_trial(at: AppTest) -> None:
    assert not _rail_drawn(at)


def _draws_a_trial(at: AppTest) -> None:
    assert _rail_drawn(at)


def _draws_the_author_editor(at: AppTest) -> None:
    assert f"author_example_reading_{AUTHOR_CHOICE}" in {w.key for w in at.selectbox}
    assert not _rail_drawn(at)


def _draws_the_data_page(at: AppTest) -> None:
    # AppTest lists nested tabs immediately after their parent. A drawing
    # has its own three inspector tabs inside Current dataset.
    inspector = (
        ["Text", "Fixations", "Words"]
        if at.session_state["data_source_choice"] == AUTHOR_CHOICE
        else []
    )
    assert [tab.label for tab in at.tabs] == [
        "Current dataset",
        *inspector,
        "Dataset library",
        "Saved work",
    ]
    assert not _rail_drawn(at)


def _shows_the_wizard(at: AppTest) -> None:
    assert at.session_state["_show_upload_wizard"] is True
    assert "cancel_add_data" in _keys(at)


def _draws_the_corpus_view(at: AppTest) -> None:
    assert at.selectbox(key="data_source_picker")
    assert not _rail_drawn(at)


def _counts_the_whole_dataset(at: AppTest) -> None:
    assert not _rail_drawn(at)
    assert "unfiltered" in at.session_state["_tutorial_context"]


def _offers_the_footer(at: AppTest) -> None:
    assert "builtin_mapping_save" in _keys(at)


CASES: dict[str, tuple[Callable[[AppTest | None], AppTest], Callable]] = {
    "empty_scanpath": (_empty(VIEW_SCANPATH), _says("Open your recordings")),
    "empty_corpus": (_empty(VIEW_CORPUS), _draws_no_trial),
    "empty_data": (_empty(VIEW_DATA), _says("No dataset open")),
    "wizard": (_wizard, _shows_the_wizard),
    "wizard_left": (_wizard_left, _shows_the_wizard),
    "author_scanpath": (
        _source_on(AUTHOR_CHOICE, VIEW_SCANPATH),
        _draws_the_author_editor,
    ),
    "author_corpus": (
        _source_on(AUTHOR_CHOICE, VIEW_CORPUS),
        _says("The drawing is empty."),
    ),
    "author_data": (_source_on(AUTHOR_CHOICE, VIEW_DATA), _draws_the_data_page),
    "manual_sample_scanpath": (
        _source_on(MANUAL_SAMPLE_CHOICE, VIEW_SCANPATH),
        _draws_a_trial,
    ),
    "manual_sample_corpus": (
        _source_on(MANUAL_SAMPLE_CHOICE, VIEW_CORPUS),
        _draws_the_corpus_view,
    ),
    "synthetic_corpus": (
        _source_on(SYNTHETIC_SOURCE, VIEW_CORPUS),
        _draws_the_corpus_view,
    ),
    "no_trials_scanpath": (_no_trials_left(VIEW_SCANPATH), _draws_no_trial),
    "no_trials_corpus": (_no_trials_left(VIEW_CORPUS), _draws_no_trial),
    "no_trials_data": (_no_trials_left(VIEW_DATA), _draws_the_data_page),
    "help_no_trials": (
        _task_help(_no_trials_left(VIEW_SCANPATH), VIEW_SCANPATH),
        _counts_the_whole_dataset,
    ),
    "help_corpus": (
        _task_help(_source_on(SYNTHETIC_SOURCE, VIEW_SCANPATH), VIEW_CORPUS),
        _draws_the_corpus_view,
    ),
    "broken_mapping_scanpath": (
        _broken_mapping(VIEW_SCANPATH),
        _says("isn't set up yet"),
    ),
    "broken_mapping_data": (_broken_mapping(VIEW_DATA), _says("Screen ID")),
    "broken_mapping_editor": (_broken_mapping_editor, _offers_the_footer),
    "link_missed_trial": (
        _link(source="demo", trial_id="no-such-trial"),
        _says("no-such-trial"),
    ),
    "link_trial": (_link(source="demo", participant="l1_1"), _draws_a_trial),
    # A source this app can't open falls back to the default dataset.
    "link_unknown_source": (_link(source="no-such-source"), _draws_a_trial),
}


@pytest.mark.parametrize("name", list(CASES))
def test_each_run_path_draws(name, monkeypatch):
    if name.startswith("empty_"):
        monkeypatch.setenv(OPEN_EMPTY_ENV, "1")
    steps, check = CASES[name]
    at = steps(None)
    check(at)
    # Every path takes the dataset card down and serves the task guides
    # from this run, however it ends.
    assert DATASET_TASK_KEY not in at.session_state
    assert "wizard_open" in at.session_state["_tutorial_context"]
    write_snapshot(f"run-{name}", snapshot(at))
