"""One ◀ ▶ that advances both compared trials.

The link is "advance both", not "keep them aligned" — the two pools have
different sizes, so the tests here pin the *increment* semantics (same ±1 on each
side, each clamped on its own) rather than any relationship between the two
positions.
"""

from __future__ import annotations

import pytest
import streamlit as st

from scanpath_studio.dataio import readings
from scanpath_studio.shared.session_keys import PENDING_COMPARE_STATE_KEY
from scanpath_studio.ui import trial_picker
from tests.conftest import editor_key


@pytest.fixture(autouse=True)
def clean_state():
    st.session_state.clear()
    yield
    st.session_state.clear()


class TestStepWithin:
    def test_moves_one_place(self):
        st.session_state["k"] = "b"
        assert trial_picker.step_within(["a", "b", "c"], "k", 1) == 2
        assert st.session_state["k"] == "c"

    def test_clamps_at_each_end(self):
        st.session_state["k"] = "c"
        assert trial_picker.step_within(["a", "b", "c"], "k", 1) == 2
        assert st.session_state["k"] == "c"
        st.session_state["k"] = "a"
        trial_picker.step_within(["a", "b", "c"], "k", -1)
        assert st.session_state["k"] == "a"

    def test_an_unknown_selection_starts_from_the_top(self):
        st.session_state["k"] = "gone"
        trial_picker.step_within(["a", "b", "c"], "k", 1)
        assert st.session_state["k"] == "b"

    def test_an_empty_list_is_a_no_op(self):
        assert trial_picker.step_within([], "k", 1) is None
        assert "k" not in st.session_state


class TestAtListEnd:
    def test_reports_each_end(self):
        st.session_state["k"] = "a"
        assert trial_picker.at_list_end(["a", "b"], "k", -1) is True
        assert trial_picker.at_list_end(["a", "b"], "k", 1) is False

    def test_an_unknown_list_answers_false_so_the_button_stays_live(self):
        """A click that turns out to be a no-op beats a button greyed out while
        the other scanpath could still move."""
        st.session_state["k"] = "a"
        assert trial_picker.at_list_end([], "k", 1) is False
        st.session_state["k"] = "not in the list"
        assert trial_picker.at_list_end(["a", "b"], "k", 1) is False


class TestTheLinkIsArmedOnlyInCompareMode:
    def test_needs_both_the_toggle_and_the_checkbox(self):
        assert trial_picker.compare_step_linked() is False
        st.session_state[trial_picker.COMPARE_STEP_LINK_KEY] = True
        # Streamlit drops the checkbox's key only at end-of-run, so a stale True
        # must not steer the main picker once compare mode is off.
        assert trial_picker.compare_step_linked() is False
        st.session_state["single_compare_toggle"] = True
        assert trial_picker.compare_step_linked() is True


class TestSteppingBWritesAnIdentity:
    """B's labels are rebuilt relative to A (📄 / 👤 markers, and the ordering),
    so once A moves, neither B's index nor its label names the same trial. The
    step therefore parks the *identity* in the pending slot the `?compare=` deep
    link already uses, and the rebuilt picker re-finds it."""

    def test_it_parks_the_next_candidates_identity(self):
        st.session_state[trial_picker.COMPARE_OPTIONS_SNAPSHOT_KEY] = [
            ("📄 t1", "p1", "t1"),
            ("📄 t2", "p2", "t2"),
            ("t3", "p3", "t3"),
        ]
        st.session_state[trial_picker.COMPARE_TRIAL_KEY] = "📄 t2"
        trial_picker.step_linked_compare(1)
        assert st.session_state[PENDING_COMPARE_STATE_KEY] == {
            "participant_id": "p3",
            "trial_id": "t3",
        }

    def test_b_stays_put_at_the_end_of_its_own_list(self):
        """No clamping of the *pair* — the side that has run
        out simply stops while the other keeps stepping."""
        st.session_state[trial_picker.COMPARE_OPTIONS_SNAPSHOT_KEY] = [
            ("t1", "p1", "t1"),
            ("t2", "p2", "t2"),
        ]
        st.session_state[trial_picker.COMPARE_TRIAL_KEY] = "t2"
        trial_picker.step_linked_compare(1)
        assert st.session_state[PENDING_COMPARE_STATE_KEY] == {
            "participant_id": "p2",
            "trial_id": "t2",
        }

    def test_no_snapshot_is_a_no_op(self):
        trial_picker.step_linked_compare(1)
        assert PENDING_COMPARE_STATE_KEY not in st.session_state


@pytest.mark.timeout(180)
class TestTheLinkedStepEndToEnd:
    """Driven through the real widgets on the bundled demo."""

    @staticmethod
    def _boot_compare():
        from tests.conftest import APP_SCRIPT

        streamlit_testing = pytest.importorskip("streamlit.testing.v1")
        at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
        at.session_state["single_compare_toggle"] = True
        at.run(timeout=90)
        assert not at.exception, at.exception
        return at

    def test_the_checkbox_is_offered_in_compare_options(self):
        at = self._boot_compare()
        boxes = [
            c
            for c in at.checkbox
            if c.key == editor_key(at, trial_picker.COMPARE_STEP_LINK_KEY)
        ]
        assert boxes, "the 'Step A + B' checkbox is missing"
        assert boxes[0].value is False, "the link must default off"

    @staticmethod
    def _compare_identity(at):
        """B's *identity*, not its label. The label is rebuilt relative to A."""
        compare = at.session_state["_share_selection"]["compare"]
        return (str(compare["participant_id"]), str(compare["trial_id"]))

    @staticmethod
    def _next_candidate(at, delta=1):
        """The candidate one place along in the list as currently rendered."""
        snapshot = at.session_state[trial_picker.COMPARE_OPTIONS_SNAPSHOT_KEY]
        labels = [row[0] for row in snapshot]
        pos = labels.index(at.session_state[trial_picker.COMPARE_TRIAL_KEY])
        row = snapshot[max(0, min(pos + delta, len(snapshot) - 1))]
        return (row[1], row[2])

    def test_linked_the_main_step_moves_both(self):
        at = self._boot_compare()
        at.checkbox(key=editor_key(at, trial_picker.COMPARE_STEP_LINK_KEY)).set_value(
            True
        ).run(timeout=90)
        assert not at.exception, at.exception
        before_a = at.session_state["single_trial_id"]
        expected_b = self._next_candidate(at)

        at.button(key="single_next_trial").click().run(timeout=90)
        assert not at.exception, at.exception
        assert at.session_state["single_trial_id"] != before_a
        # The identity resolved against the pre-step list — which is the whole
        # point: after A moved, B's list is re-ordered and re-labelled, so an
        # index or a label would have named a different trial.
        assert self._compare_identity(at) == expected_b

    def test_stepping_the_main_trial_does_not_skip_the_compared_one(self):
        """B never skips to a different trial while A walks.

        B's picker is keyed on a *label*, and the labels are rebuilt relative to
        A (📄 same-text / 👤 same-participant markers are computed against the
        selected trial). So the moment A moves to another text, a stored label
        matches nothing and the picker would fall back to the first candidate.
        B is therefore remembered by identity and its label re-resolved each run.
        """
        at = self._boot_compare()
        before = self._compare_identity(at)
        first_label = at.session_state["single_compare_trial"]
        relabelled = False

        # Walk A several trials — enough to cross a text boundary, which is what
        # re-labels B's pool.
        for _ in range(4):
            at.button(key="single_next_trial").click().run(timeout=90)
            assert not at.exception, at.exception
            after = self._compare_identity(at)
            if after != before:
                raise AssertionError(
                    f"the compared trial changed on its own: {before} → {after}"
                )
            relabelled |= at.session_state["single_compare_trial"] != first_label
        # …and prove the walk actually exercised the failure mode: B kept the
        # same trial while its *label* changed underneath it.
        assert relabelled, "B's label never changed — the regression wasn't exercised"

    def test_a_users_pick_wins_over_the_remembered_identity(self):
        """Re-resolving by identity must not undo a fresh selection on the next
        run."""
        at = self._boot_compare()
        picker = at.selectbox(key=editor_key(at, "single_compare_trial"))
        before = picker.value
        # By index: the options are the labels as shown, not the values.
        other = next(i for i in range(len(picker.options)) if i != picker.index)
        at = picker.select_index(other).run(timeout=90)
        assert not at.exception, at.exception
        assert at.selectbox(key=editor_key(at, "single_compare_trial")).index == other
        assert at.session_state["single_compare_trial"] != before

    def test_the_link_works_from_the_compare_pickers_arrows_too(self):
        at = self._boot_compare()
        at.checkbox(key=editor_key(at, trial_picker.COMPARE_STEP_LINK_KEY)).set_value(
            True
        ).run(timeout=90)
        options = at.session_state[trial_picker.trial_options_snapshot_key("single")]
        expected_a = options[options.index(at.session_state["single_trial_id"]) + 1]

        at.button(key="single_compare_next").click().run(timeout=90)
        assert not at.exception, at.exception
        assert at.session_state["single_trial_id"] == expected_a

    @pytest.mark.parametrize("arrow_first", [True, False])
    @pytest.mark.parametrize("view", ["", "__slider"])
    def test_b_steps_from_the_choice_submitted_with_its_arrow(self, arrow_first, view):
        from streamlit.proto.WidgetStates_pb2 import WidgetStates

        at = self._boot_compare()
        snapshot = at.session_state[trial_picker.COMPARE_OPTIONS_SNAPSHOT_KEY]
        target = next(
            i
            for i, row in enumerate(snapshot[:-1])
            if row[0] != at.session_state[trial_picker.COMPARE_TRIAL_KEY]
        )
        picker = at.select_slider if view else at.selectbox
        selection = picker(key=editor_key(at, trial_picker.COMPARE_TRIAL_KEY, view))
        picked = selection.set_value(snapshot[target][0])._widget_state
        arrow = at.button(key="single_compare_next").click()._widget_state
        at._run(
            WidgetStates(widgets=[arrow, picked] if arrow_first else [picked, arrow])
        )
        assert not at.exception
        assert self._compare_identity(at) == snapshot[target + 1][1:]

    def test_bs_own_arrow_never_silently_reverts_b(self):
        """B's own step moves B on every click; it never snaps back.

        B's step has to write `_COMPARE_IDENTITY_KEY`, not only the *label*
        (`single_compare_trial`). Otherwise the next run's by-identity
        reconciliation — which exists so A's move relabelling B's pool (📄/👤
        markers) doesn't strand a stale label — reads the *pre-click* identity
        and silently snaps B back to it. That shows only on the steps that
        change one of B's markers, so it looks intermittent rather than broken.
        """
        at = self._boot_compare()
        at.checkbox(key=editor_key(at, trial_picker.COMPARE_STEP_LINK_KEY)).set_value(
            True
        ).run(timeout=90)
        assert not at.exception, at.exception

        seen_b = [self._compare_identity(at)]
        seen_a = [at.session_state["single_trial_id"]]
        for _ in range(6):
            at.button(key="single_compare_next").click().run(timeout=90)
            assert not at.exception, at.exception
            seen_b.append(self._compare_identity(at))
            seen_a.append(at.session_state["single_trial_id"])

        stalls = [i for i in range(1, len(seen_b)) if seen_b[i] == seen_b[i - 1]]
        assert not stalls, f"B silently reverted after click(s) {stalls}: {seen_b}"
        assert len(set(seen_a)) == len(seen_a), (
            f"A did not advance on every linked click: {seen_a}"
        )

    # -- B's position under linked stepping ---------------------------------
    # Stepping by identity lands B on the right trial, but its *position* can
    # still leap: the default order ranks B's pool relative to A, 📄 same-text
    # first, so A crossing into another text re-lays the whole track. Linking
    # pins the order to Trial ID, which is the only thing that makes "one notch
    # along" mean anything.

    @staticmethod
    def _compare_position(at):
        snapshot = at.session_state[trial_picker.COMPARE_OPTIONS_SNAPSHOT_KEY]
        labels = [row[0] for row in snapshot]
        return labels.index(at.session_state[trial_picker.COMPARE_TRIAL_KEY])

    def test_linked_puts_the_pool_in_data_order(self):
        """The order A walks by default, so both step along one track —
        the same list as choosing ⇅ *Data order* by hand."""
        at = self._boot_compare()
        at.selectbox(key=editor_key(at, "single_compare_order")).set_value(
            trial_picker.TRIAL_SORT_DATA_ORDER
        )
        at.run(timeout=90)
        chosen = [
            row[2]
            for row in at.session_state[trial_picker.COMPARE_OPTIONS_SNAPSHOT_KEY]
        ]
        at = self._boot_compare()
        at.checkbox(key=editor_key(at, trial_picker.COMPARE_STEP_LINK_KEY)).set_value(
            True
        ).run(timeout=90)
        assert not at.exception, at.exception
        ids = [
            row[2]
            for row in at.session_state[trial_picker.COMPARE_OPTIONS_SNAPSHOT_KEY]
        ]
        assert ids == chosen
        assert ids != trial_picker.sort_trial_options(ids, None)

    def test_unlinked_the_relation_ranking_still_leads(self):
        """The pin is scoped to linking — 📄-first is what makes B easy to
        *pick*, and it stays the default the rest of the time."""
        at = self._boot_compare()
        first_label = at.session_state[trial_picker.COMPARE_OPTIONS_SNAPSHOT_KEY][0][0]
        assert first_label.startswith(readings.SAME_TEXT_MARKER), first_label

    def test_the_pin_does_not_rewrite_the_users_chosen_sort(self):
        """Same rule as a mode-gated control: resolve, never write back, or
        un-linking would silently leave the user on a sort they never picked."""
        at = self._boot_compare()
        at.checkbox(key=editor_key(at, trial_picker.COMPARE_STEP_LINK_KEY)).set_value(
            True
        ).run(timeout=90)
        from scanpath_studio.ui.tabs import _CMP_SORT_DEFAULT

        assert at.session_state["single_compare_order"] == _CMP_SORT_DEFAULT

    def test_bs_position_holds_still_while_a_walks_across_texts(self):
        at = self._boot_compare()
        at.checkbox(key=editor_key(at, trial_picker.COMPARE_STEP_LINK_KEY)).set_value(
            True
        ).run(timeout=90)
        before = self._compare_position(at)
        for _ in range(4):
            at.button(key="single_next_trial").click().run(timeout=90)
            assert not at.exception, at.exception
            after = self._compare_position(at)
            # One notch for the linked step, at most one more for A leaving the
            # pool and its predecessor rejoining it.
            assert abs(after - before) <= 2, f"B's position jumped {before} → {after}"
            before = after
