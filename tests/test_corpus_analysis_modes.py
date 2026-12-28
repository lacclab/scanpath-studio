"""The Corpus Analysis page in each of its subtabs and views, as the app draws it.

Each case boots the app on the bundled demo, opens Corpus Analysis on one
subtab, sets the case's session values and runs it again. None may raise, and
each view the case picks is the one drawn. With ``SCANPATH_SNAPSHOT`` set, each
case writes its rendered tree (`tests/element_tree.py`), so a change that only
moves code can be checked against main's.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import pytest

from scanpath_studio.ui import corpus_tab
from scanpath_studio.ui.corpus_tab import CorpusView
from tests.conftest import APP_SCRIPT, editor_owners, pin_view
from tests.element_tree import snapshot, write_snapshot

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

#: The tiny two-line trial the app offers as a data source in tests.
SYNTHETIC_SOURCE = "Synthetic test trial"


def _offered(views: tuple[CorpusView[Any], ...]) -> tuple[str, ...]:
    """A registry's views this build offers: a ``computed`` one needs the
    computed measures, which the demo app runs without."""
    return tuple(view.name for view in views if not view.computed)


PER_TEXT_VIEWS = _offered(corpus_tab._TEXT_VIEWS)
#: Their stored values; the first is labelled *Compare with other participants*.
PER_PARTICIPANT_VIEWS = _offered(corpus_tab._READER_VIEWS)
#: One group's views, drawn with *Compare two groups* off.
ONE_GROUP_VIEWS = _offered(corpus_tab._GROUP_VIEWS)
GROUP_VIEWS = _offered(corpus_tab._GROUPS_VIEWS)


class Case(NamedTuple):
    subtab: str
    state: dict[str, Any]
    synthetic: bool = False


def _slug(text: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in text.lower()).strip("_")


CASES: dict[str, Case] = {
    "overview": Case("Overview", {}),
    "overview_synthetic": Case("Overview", {}, synthetic=True),
    **{
        f"per_text_{_slug(view)}": Case("Per text", {"ptext_view": view})
        for view in PER_TEXT_VIEWS
    },
    "per_text_paragraph_median": Case(
        "Per text",
        {"ptext_screen": "Paragraph", "ptext_agg": "median", "ptext3_spread": "IQR"},
    ),
    "per_text_skip_rate": Case(
        "Per text", {"ptext_measure": "Skip rate", "ptext_view": PER_TEXT_VIEWS[0]}
    ),
    **{
        f"per_participant_{_slug(view)}": Case("Per participant", {"prdr_view": view})
        for view in PER_PARTICIPANT_VIEWS
    },
    "per_participant_box": Case(
        "Per participant", {"prdr_view": PER_PARTICIPANT_VIEWS[0], "prdr7_kind": "box"}
    ),
    **{
        f"groups_{_slug(view)}": Case("Groups", {"cmp_view": view})
        for view in GROUP_VIEWS
    },
    **{
        f"groups_one_{_slug(view)}": Case(
            "Groups", {"groups_compare": False, "pgrp_view": view}
        )
        for view in ONE_GROUP_VIEWS
    },
    "groups_by_correctness": Case("Groups", {"cmp_field": "is_correct"}),
    "groups_filter_sets": Case("Groups", {"cmp_mode": "Independent filter sets"}),
}


def _page(name: str) -> AppTest:
    case = CASES[name]
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    if case.synthetic:
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
    at.run()
    assert not at.exception, at.exception
    pin_view(at, "Corpus Analysis")
    at.session_state["ui_mode"] = "full"
    at.session_state["corpus_subtab"] = case.subtab
    for key, value in case.state.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.mark.parametrize("name", list(CASES))
def test_the_page_draws_every_view(name):
    at = _page(name)
    # Each choice the case makes is the one on screen.
    owners = editor_owners(at)
    shown = {
        owners.get(widget.key, widget.key): widget.value
        for widget in [*at.selectbox, *at.radio, *at.toggle]
    }
    for key, value in CASES[name].state.items():
        assert shown.get(key) == value, (key, shown.get(key))
    write_snapshot(f"corpus-{name}", snapshot(at))
