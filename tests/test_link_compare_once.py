"""A link opens its comparison once.

The link stays in the address bar for the whole session and is read again on
every rerun, so what it hands over must not come back over what the user picks
afterwards: scanpath B, its screen and its own settings.
"""

from __future__ import annotations

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio.dataio.synthetic import (
    make_multipart_synthetic_data,
    make_synthetic_fixations,
    make_synthetic_words,
)
from scanpath_studio.shared.session_keys import (
    COMPARE_EXTRA_COUNT,
    COMPARE_IDENTITY_STATE_KEY,
    PENDING_COMPARE_STATE_KEY,
    SINGLE_COMPARE_SCREEN_ID,
    SINGLE_COMPARE_TOGGLE,
    SINGLE_SCREEN_ID,
    compare_extra_key,
)
from scanpath_studio.ui import data_source, dataset_registry, tabs, url_state
from tests.conftest import APP_SCRIPT, editor_key

pytestmark = pytest.mark.timeout(240)

DEMO_B = ("l37_273", "l37_273_2_2_2_Adv")
DEMO_C = ("l7_183", "l7_183_2_1_2_Ele")
LAB_B = ("p2", "t2")
LINKS = {
    "demo": ({"source": "demo"}, DEMO_B),
    "private": ({"dataset": "Lab", "dataset_id": "sender"}, LAB_B),
}


def _copies(frame: pd.DataFrame) -> pd.DataFrame:
    return pd.concat(
        [
            frame.assign(participant_id=reader, trial_id=trial)
            for reader in ("p1", "p2")
            for trial in ("t1", "t2", "t3")
        ],
        ignore_index=True,
    )


def _entry(words: pd.DataFrame, fixations: pd.DataFrame) -> dict:
    return {
        "words": words,
        "fixations": fixations,
        "raw_gaze": pd.DataFrame(),
        "filter_fields": [],
        "composite_trial_columns": [],
    }


def _open(query: dict[str, str], datasets: dict | None = None) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["_datasets"] = datasets or {
        "Lab": _entry(
            _copies(make_synthetic_words()), _copies(make_synthetic_fixations())
        )
    }
    at.query_params.update({"ui": "full", "v": "2", **query})
    return _run(at)


def _run(element) -> AppTest:
    at = element.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def _b(at: AppTest) -> tuple[str, str]:
    """The reading B's figure and share link show."""
    compare = at.session_state["_share_selection"]["compare"]
    return str(compare["participant_id"]), str(compare["trial_id"])


def _state(at: AppTest, key: str) -> object:
    return at.session_state[key] if key in at.session_state else None


def _trial_b(at: AppTest):
    return at.selectbox(key=editor_key(at, "single_compare_trial"))


def _missing_b(at: AppTest) -> list[str]:
    return [w.value for w in at.warning if "Couldn't restore scanpath B" in w.value]


@pytest.fixture(params=LINKS)
def linked(request) -> AppTest:
    query, b = LINKS[request.param]
    at = _open({**query, "compare": ":".join(b)})
    assert _b(at) == b
    return at


def _pick(at: AppTest) -> AppTest:
    picker = _trial_b(at)
    other = next(i for i in range(len(picker.options)) if i not in (0, picker.index))
    return _run(picker.select_index(other))


def _next(at: AppTest) -> AppTest:
    return _run(at.button(key="single_compare_next").click())


def _slide(at: AppTest) -> AppTest:
    slider = at.select_slider(key=editor_key(at, "single_compare_trial", "__slider"))
    labels = [row[0] for row in at.session_state["_compare_options_snapshot"]]
    return _run(
        slider.set_value(next(o for o in reversed(labels) if o != slider.value))
    )


def _linked_next(at: AppTest) -> AppTest:
    at.session_state["single_compare_step_linked"] = True
    at = _run(at)
    return _run(at.button(key="single_compare_next").click())


@pytest.mark.parametrize("kind", LINKS)
def test_a_link_opens_c_and_d_beside_any_b(kind):
    """C and D are of A's dataset whichever dataset B comes from. They open
    once, as B does."""
    query, b = LINKS[kind]
    lab = kind == "private"
    a = {"cmp_dataset": "Lab", "cmp_dataset_id": "sender"} if lab else {}
    source = {"source": "demo"} if lab else query
    d = ("l37_273", "l37_273_2_1_2_Ele")
    at = _open(
        {
            **source,
            **a,
            "compare": ":".join(b),
            "compare2": ":".join(DEMO_C),
            "compare3": ":".join(d),
            "cmp_c_word_box_fill_opacity": "0.7",
        }
    )
    assert _b(at) == b
    extras = at.session_state["_share_selection"]["compare_extras"]
    assert [reading.ids for reading in extras] == [DEMO_C, d]
    # Named without a screen, a sample-data reading opens on its paragraph.
    assert [reading.screen for reading in extras] == ["Paragraph", "Paragraph"]
    assert _state(at, "cmp2_word_box_fill_opacity") == 0.7
    at.session_state[COMPARE_EXTRA_COUNT] = 1
    assert _run(_run(at)).session_state[COMPARE_EXTRA_COUNT] == 1


@pytest.mark.parametrize("change", [_pick, _next, _slide, _linked_next])
def test_the_users_b_stays(linked, change):
    before = _b(linked)
    at = change(linked)
    chosen = _b(at)
    assert chosen != before
    for _ in range(2):  # reruns that have nothing to do with B
        at = _run(at)
        assert _b(at) == chosen


def test_changing_a_or_leaving_compare_keeps_the_users_b(linked):
    at = _pick(linked)
    chosen = _b(at)
    a = at.session_state["_share_selection"]["trial_id"]
    at = _run(at.button(key="single_next_trial").click())
    assert at.session_state["_share_selection"]["trial_id"] != a
    assert _b(at) == chosen
    for on in (False, True):
        at.session_state[SINGLE_COMPARE_TOGGLE] = on
        at = _run(at)
        assert at.session_state[SINGLE_COMPARE_TOGGLE] is on
    assert _b(_run(at)) == chosen


def test_removing_b_moves_c_up_with_its_own_settings():
    query = {
        "source": "demo",
        "compare": ":".join(DEMO_B),
        "compare2": ":".join(DEMO_C),
        "cmp_b_word_box_fill_opacity": "0.7",
    }
    at = _open(query)
    assert _b(at) == DEMO_B
    assert _state(at, "cmp1_word_box_fill_opacity") == 0.7
    at = _run(_run(at.button(key="compare_remove_b").click()))
    assert _b(at) == DEMO_C
    assert at.session_state[COMPARE_EXTRA_COUNT] == 0
    # C followed the figure's opacity, and does as B; its old slot is empty.
    assert _state(at, "cmp1_word_box_fill_opacity") is None
    assert _state(at, compare_extra_key(2, "trial")) is None
    at = _run(_run(at.button(key="compare_remove_b").click()))
    assert at.session_state[SINGLE_COMPARE_TOGGLE] is False


def test_a_link_for_another_b_opens_it(linked):
    first = _b(linked)
    at = _pick(linked)
    snapshot = [row[1:] for row in at.session_state["_compare_options_snapshot"]]
    second = next(ids for ids in snapshot if ids not in (first, _b(at)))
    at.session_state[SINGLE_COMPARE_TOGGLE] = False
    for target in (second, first):
        at.query_params["compare"] = ":".join(target)
        at = _run(_run(at))
        assert at.session_state[SINGLE_COMPARE_TOGGLE] is True
        assert _b(at) == target


@pytest.mark.parametrize("kind", LINKS)
def test_a_b_that_is_not_there_is_reported_once(kind):
    at = _open({**LINKS[kind][0], "compare": "nobody:nothing"})
    assert len(_missing_b(at)) == 1
    at = _pick(at)
    chosen = _b(at)
    assert not _missing_b(at)
    assert _b(_run(at)) == chosen


def test_the_link_waits_while_the_sample_data_stands_in(monkeypatch):
    """The corpus isn't here on the first runs, so its trials aren't listed."""
    monkeypatch.setattr(tabs, "sample_data_stands_in", lambda session: True)
    at = _open({"dataset": "Lab", "compare": "p9:later"})
    assert not _missing_b(at)
    assert at.session_state[PENDING_COMPARE_STATE_KEY]["trial_id"] == "later"
    at = _pick(at)
    chosen = _b(at)
    assert _b(_run(at)) == chosen
    monkeypatch.setattr(tabs, "sample_data_stands_in", lambda session: False)
    assert len(_missing_b(_run(at))) == 1


def test_a_stand_in_is_what_the_loader_reported():
    assert not data_source.sample_data_stands_in({})
    assert data_source.sample_data_stands_in(
        {dataset_registry.PLACEHOLDER_SHOWN_KEY: True}
    )


def test_a_removed_screen_is_not_refilled_from_the_link():
    """A trial without screens clears the picker's screen; the next one with
    screens opens on its first."""
    words, fixations = make_multipart_synthetic_data()
    screens = list(words["screen_id"].unique())
    plain_words, plain_fixations = make_synthetic_words(), make_synthetic_fixations()
    lab = _entry(
        pd.concat([words, plain_words], ignore_index=True),
        pd.concat([fixations, plain_fixations], ignore_index=True),
    )
    multipart = words["trial_id"].iloc[0]
    query = {"dataset": "Lab", "trial_id": multipart, "screen": screens[-1]}
    at = _open(query, {"Lab": lab})
    assert _state(at, SINGLE_SCREEN_ID) == screens[-1]
    at = _run(_run(at.button(key="single_next_trial").click()))
    assert _state(at, SINGLE_SCREEN_ID) is None
    at = _run(_run(at.button(key="single_prev_trial").click()))
    assert _state(at, SINGLE_SCREEN_ID) == screens[0]


class TestTheReader:
    """`apply_url_preset` alone, over a plain session."""

    @pytest.fixture
    def session(self, monkeypatch) -> dict:
        state: dict = {}
        monkeypatch.setattr(url_state.st, "session_state", state)
        return state

    @staticmethod
    def _read(monkeypatch, **query: str) -> None:
        monkeypatch.setattr(url_state.st, "query_params", {"v": "2", **query})
        url_state.apply_url_preset()

    def test_b_waits_until_its_picker_takes_it(self, monkeypatch, session):
        for _ in range(3):  # runs that stop before B's picker is drawn
            self._read(monkeypatch, compare="p:t", cmp_screen="s2")
        assert session[PENDING_COMPARE_STATE_KEY]["trial_id"] == "t"
        assert session[SINGLE_COMPARE_SCREEN_ID] == "s2"

    def test_cancelling_bs_load_drops_the_waiting_reading(self, monkeypatch, session):
        self._read(monkeypatch, compare="p:t", cmp_source="demo")
        monkeypatch.setattr(tabs.st, "session_state", session)
        tabs._cancel_compare_source(("compare_dataset", "s", "demo"))
        self._read(monkeypatch, compare="p:t", cmp_source="demo")
        assert PENDING_COMPARE_STATE_KEY not in session

    def test_another_link_drops_what_it_does_not_name(self, monkeypatch, session):
        self._read(monkeypatch, compare="p:t", cmp_screen="s2", compare2="p:u")
        session[COMPARE_IDENTITY_STATE_KEY] = ("p", "t")
        self._read(monkeypatch, compare="p:v")
        assert session[PENDING_COMPARE_STATE_KEY]["trial_id"] == "v"
        assert SINGLE_COMPARE_SCREEN_ID not in session
        assert COMPARE_IDENTITY_STATE_KEY not in session
        assert session[COMPARE_EXTRA_COUNT] == 0

    def test_a_b_that_cannot_open_leaves_no_c_or_d(self, monkeypatch, session):
        """Neither the link's nor the recipient's own from the recovery cache."""
        session[compare_extra_key(2, "trial")] = "mine:own"
        session[COMPARE_EXTRA_COUNT] = 1
        self._read(monkeypatch, compare="p:t", cmp_dataset="Study", compare2="p:u")
        assert "Only scanpath A is open" in url_state.resolve_link_compare_source("Lab")
        assert session[COMPARE_EXTRA_COUNT] == 0
        assert session[compare_extra_key(2, "trial")] is None

    @pytest.mark.parametrize("slot", ["a", "b", "c", "d"])
    def test_an_opacity_set_back_to_the_figures_stays_so(
        self, monkeypatch, session, slot
    ):
        key = f"cmp{'abcd'.index(slot)}_word_box_fill_opacity"
        self._read(monkeypatch, **{f"cmp_{slot}_word_box_fill_opacity": "0.7"})
        assert session.pop(key) == 0.7
        self._read(monkeypatch, **{f"cmp_{slot}_word_box_fill_opacity": "0.7"})
        assert key not in session
        # A design takes the link's settings off the URL; Undo puts them back.
        self._read(monkeypatch, compare="p:t")
        self._read(monkeypatch, **{f"cmp_{slot}_word_box_fill_opacity": "0.7"})
        assert key not in session
