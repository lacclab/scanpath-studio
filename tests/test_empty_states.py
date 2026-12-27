"""Empty states that name the cause and offer the next action.

(a) The filters emptied the trial pool — which filter, and how many trials it
drops on its own. (b) A public corpus isn't on disk yet.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio.dataio.data import count_trials, diagnose_filters, filter_trials
from scanpath_studio.dataio.trial_filters import (
    Annotation,
    Membership,
    Participants,
    TrialFilters,
)

#: The participant picker keeping p1 alone.
_ONLY_P1 = TrialFilters((Participants(("p1",), ("filter_participants",), ("p1",)),))


@pytest.fixture
def pool() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Six trials: 3 participants × 2 difficulty levels."""
    rows = [
        {"participant_id": p, "trial_id": f"{p}_{d}", "difficulty_level": d, "x": 1.0}
        for p in ("p1", "p2", "p3")
        for d in ("Adv", "Ele")
    ]
    frame = pd.DataFrame(rows)
    return frame, frame


class TestCountTrials:
    def test_counts_distinct_participant_trial_pairs(self, pool):
        assert count_trials(*pool) == 6

    def test_unions_both_frames(self, pool):
        words, _ = pool
        empty = pd.DataFrame()
        assert count_trials(words, empty) == 6
        assert count_trials(empty, words) == 6

    def test_empty_everywhere_is_zero(self):
        assert count_trials(pd.DataFrame(), pd.DataFrame()) == 0

    def test_frames_without_the_key_columns_are_skipped(self):
        assert count_trials(pd.DataFrame({"x": [1, 2]}), pd.DataFrame()) == 0


class TestDiagnoseFilters:
    def test_names_the_filter_that_empties_the_pool_on_its_own(self, pool):
        words, fixations = pool
        report = diagnose_filters(
            words,
            fixations,
            [
                ("Participant", lambda w, f: filter_trials(w, f, participants=["p1"])),
                (
                    "Difficulty",
                    lambda w, f: filter_trials(
                        w, f, metadata={"difficulty_level": {"Nope"}}
                    ),
                ),
            ],
        )
        by_label = {row["label"]: row for row in report}
        assert by_label["Participant"]["kept"] == 2
        assert by_label["Participant"]["empties"] is False
        assert by_label["Difficulty"]["kept"] == 0
        assert by_label["Difficulty"]["empties"] is True

    def test_each_filter_is_measured_against_the_unfiltered_pool(self, pool):
        """Not cumulatively — otherwise the report blames whichever ran last."""
        words, fixations = pool
        report = diagnose_filters(
            words,
            fixations,
            [
                ("A", lambda w, f: filter_trials(w, f, participants=["p1"])),
                ("B", lambda w, f: filter_trials(w, f, participants=["p2"])),
            ],
        )
        assert [row["kept"] for row in report] == [2, 2]
        assert [row["dropped"] for row in report] == [4, 4]

    def test_a_lethal_combination_leaves_every_step_non_empty(self, pool):
        """p1 ∩ Ele is fine; p1 ∩ 'no such difficulty' is the empties case above.
        Here each step keeps trials, so the caller reports the intersection."""
        words, fixations = pool
        report = diagnose_filters(
            words,
            fixations,
            [
                ("Participant", lambda w, f: filter_trials(w, f, participants=["p1"])),
                (
                    "Difficulty",
                    lambda w, f: filter_trials(
                        w, f, metadata={"difficulty_level": {"Adv"}}
                    ),
                ),
            ],
        )
        assert not any(row["empties"] for row in report)

    def test_no_steps_is_an_empty_report(self, pool):
        assert diagnose_filters(*pool, []) == []

    def test_a_step_carries_the_session_keys_that_reset_it(self, pool):
        """So the panel can offer "clear just this filter" — the report is the
        only place that knows which filter a given row *is*."""
        words, fixations = pool
        (row,) = diagnose_filters(
            words,
            fixations,
            [
                (
                    "Participant",
                    lambda w, f: filter_trials(w, f, participants=["p1"]),
                    ("filter_participants",),
                )
            ],
        )
        assert row["keys"] == ("filter_participants",)

    def test_a_step_without_keys_still_works(self, pool):
        (row,) = diagnose_filters(
            *pool, [("A", lambda w, f: filter_trials(w, f, participants=["p1"]))]
        )
        assert row["keys"] == ()


class TestClearOneTrialFilter:
    """Clearing a single culprit, not everything."""

    def test_drops_only_the_named_key(self):
        import streamlit as st

        from scanpath_studio.ui.trial_filters_ui import clear_trial_filter

        st.session_state["filter_participants"] = ["p1"]
        st.session_state["filter_difficulty_level"] = ["Adv"]
        st.session_state["_trial_filters"] = _ONLY_P1

        clear_trial_filter("filter_participants")

        assert "filter_participants" not in st.session_state
        assert st.session_state["filter_difficulty_level"] == ["Adv"]
        # The derived cache must go too, or the same run keeps filtering.
        assert "_trial_filters" not in st.session_state

    def test_an_absent_key_is_not_an_error(self):
        from scanpath_studio.ui.trial_filters_ui import clear_trial_filter

        clear_trial_filter("filter_never_set")  # must not raise

    def test_the_other_filters_survive_a_run_without_the_funnel(self, pool):
        """The empty-pool panel replaces the view, funnel and all, so on
        that run Streamlit has dropped every ``filter_*`` widget key and only the
        ``_trial_filters_raw`` mirror remembers them. Clearing one culprit must
        leave the rest of that mirror alone, and with the frames it re-derives
        the pool on the same run rather than one run late."""
        import streamlit as st

        from scanpath_studio.ui.trial_filters_ui import clear_trial_filter

        for key in list(st.session_state):
            del st.session_state[key]
        st.session_state["_trial_filters_raw"] = {
            "filter_participants": ["p1"],
            "filter_favorites": True,
        }
        st.session_state["_trial_filters"] = _ONLY_P1

        clear_trial_filter("filter_favorites", frames=pool)

        assert st.session_state["_trial_filters_raw"] == {"filter_participants": ["p1"]}
        assert st.session_state["filter_participants"] == ["p1"]
        assert "filter_favorites" not in st.session_state
        assert st.session_state["_trial_filters"] == _ONLY_P1

    def test_filters_a_reloaded_module_left_are_derived_again(self, pool):
        """A code reload leaves the stored filters an instance of a class that
        is gone. Given the frames the panel filters, the same run derives them
        again from the widgets; without them it reads them as no filter."""
        import streamlit as st

        from scanpath_studio.ui.trial_filters_ui import read_trial_filters

        for key in list(st.session_state):
            del st.session_state[key]
        st.session_state["filter_participants"] = ["p1"]
        st.session_state["_trial_filters"] = type("TrialFilters", (), {})()

        assert read_trial_filters() == TrialFilters()
        assert read_trial_filters(frames=(*pool, None)) == _ONLY_P1
        assert st.session_state["_trial_filters"] == _ONLY_P1


class TestFilterResetKeys:
    """The Narrow-by *Text* multiselect narrows the text column but lives under
    `filter_text_id`, so the reset key can't be derived from the column name and
    each filter has to carry the keys that set it."""

    def test_the_text_filter_carries_its_widget_key_not_its_column(self):
        import streamlit as st

        from scanpath_studio.ui.trial_filters_ui import _compute_trial_filters

        st.session_state.clear()
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p2"],
                "trial_id": ["a", "b"],
                "unique_text_id": ["t1", "t2"],
                "x": [1.0, 2.0],
                "y": [1.0, 2.0],
                "duration_ms": [100, 100],
            }
        )
        words = fixations[["participant_id", "trial_id", "unique_text_id"]].assign(
            word_id=0
        )
        st.session_state["filter_text_id"] = ["t1"]
        result = _compute_trial_filters(words, fixations)
        assert result.filters == (
            Membership("unique_text_id", frozenset({"t1"}), ("filter_text_id",)),
        )

    def test_each_diagnosis_step_clears_the_keys_its_filter_carries(self):
        import streamlit as st

        from scanpath_studio.ui.app import _filter_diagnosis_steps

        st.session_state.clear()
        steps = _filter_diagnosis_steps(
            TrialFilters(
                (
                    Participants(("p1",), ("filter_participants",)),
                    Membership("paragraph_id", frozenset({"1"}), ("filter_text_id",)),
                    Membership(
                        "difficulty_level",
                        frozenset({"Adv"}),
                        ("filter_difficulty_level",),
                    ),
                    Annotation("favorites_only", (), ("filter_favorites",)),
                    Annotation("required_tags", ("good",), ("filter_req_tags",)),
                    Annotation("excluded_tags", ("bad",), ("filter_exc_tags",)),
                )
            )
        )
        assert [s[2] for s in steps] == [
            ("filter_participants",),
            ("filter_text_id",),  # NOT filter_paragraph_id
            ("filter_difficulty_level",),
            ("filter_favorites",),
            ("filter_req_tags",),
            ("filter_exc_tags",),
        ]


class TestClearTrialFilters:
    def test_drops_every_filter_key_and_the_derived_results(self):
        import streamlit as st

        from scanpath_studio.ui.trial_filters_ui import clear_trial_filters

        st.session_state["filter_participants"] = ["p1"]
        st.session_state["filter_difficulty_level"] = ["Adv"]
        st.session_state["filter_favorites"] = True
        st.session_state["_trial_filters"] = _ONLY_P1
        st.session_state["_trial_filters_raw"] = {"filter_participants": ["p1"]}
        st.session_state["global_show_fixations"] = True  # unrelated — must survive

        clear_trial_filters()

        assert not [k for k in st.session_state if str(k).startswith("filter_")]
        assert "_trial_filters" not in st.session_state
        assert "_trial_filters_raw" not in st.session_state
        assert st.session_state["global_show_fixations"] is True


class TestDatasetUnavailableState:
    """A missing corpus is recorded for the main-area empty state."""

    def test_missing_download_corpus_offers_the_download_inline(self):
        import streamlit as st

        from scanpath_studio.ui import dataset_registry

        st.session_state.pop(dataset_registry.UNAVAILABLE_KEY, None)
        ready = dataset_registry._dataset_access_status(
            st,
            root="/nowhere",
            present=False,
            download=lambda root: None,
            size_hint="~45 MB",
            key_prefix="potec",
            label="PoTeC",
        )
        note = st.session_state[dataset_registry.UNAVAILABLE_KEY]
        assert ready is False
        assert note["label"] == "PoTeC"
        assert note["size_hint"] == "~45 MB"
        assert note["download"] is not None

    def test_a_present_corpus_records_nothing(self):
        import streamlit as st

        from scanpath_studio.ui import dataset_registry

        st.session_state.pop(dataset_registry.UNAVAILABLE_KEY, None)
        assert (
            dataset_registry._dataset_access_status(
                st, root="/here", present=True, download=lambda root: None
            )
            is True
        )
        assert dataset_registry.UNAVAILABLE_KEY not in st.session_state

    @pytest.mark.timeout(240)
    def test_the_note_does_not_outlive_a_run_that_stops_at_a_mapping(self, tmp_path):
        """A run that returns at the mapping-problems exit never reaches the
        panel that consumes the note, so the note must not carry over: the next
        run — on another dataset — would say PoTeC "isn't here yet" above the
        demo."""
        from streamlit.testing.v1 import AppTest

        from scanpath_studio.ui import app, dataset_registry
        from tests.conftest import APP_SCRIPT

        def missing_note(at) -> bool:
            return any("isn't here yet" in str(m.value) for m in at.markdown)

        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.session_state["data_source_choice"] = app.PUBLIC_DATASETS_CHOICE
        at.session_state["public_dataset_choice"] = "PoTeC — Potsdam Textbook Corpus"
        at.session_state["potec_dir"] = str(tmp_path)  # empty → not on disk
        at.run()
        assert not at.exception, at.exception
        assert missing_note(at)
        # The demo stands in for PoTeC; unmap a field it needs (as a restored
        # settings file can), and the run leaves at the mapping-problems
        # return, before the note is shown.
        at.session_state["col_map_fix_trial"] = []
        at.run()
        assert not at.exception, at.exception
        assert not missing_note(at)
        at.session_state["data_source_choice"] = app.DEMO_CHOICE
        at.run()
        assert not at.exception, at.exception
        assert not missing_note(at)
        assert dataset_registry.UNAVAILABLE_KEY not in at.session_state


@pytest.mark.timeout(180)
class TestADeadEndStillShowsTheWayOut:
    """A mapping that can't be satisfied (or a filter that empties the pool)
    returns early, but the "⏳ Loading…" banner is still cleared and 📂 Available
    datasets still drawn — otherwise the Data page the warning sends you to
    would show a stuck spinner over a heading with no table under it, and no
    way to switch to another dataset."""

    def test_a_broken_mapping_leaves_the_datasets_table_and_no_spinner(self):
        from streamlit.testing.v1 import AppTest

        from scanpath_studio.shared.constants import VIEW_DATA
        from tests.conftest import APP_SCRIPT, pin_view

        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.run()
        at.session_state["col_map_fix_trial"] = []
        at.run()
        pin_view(at, VIEW_DATA)
        at.run()
        assert not at.exception, at.exception
        assert not [i for i in at.info if i.value.startswith("Loading")]
        from scanpath_studio.ui.app import DATASET_TABLE_ROWS_KEY

        # The table's rows, by value (it is not a dataframe).
        assert at.session_state[DATASET_TABLE_ROWS_KEY]


@pytest.mark.timeout(180)
def test_a_relative_data_directory_names_the_folder_it_downloads_to():
    """A relative box (`data/PoTeC`) names the folder it resolves to: an
    installed copy downloads to the per-user data home (on Windows
    `%LOCALAPPDATA%`), and unnamed, the finished download would look lost."""
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.shared.constants import VIEW_DATA
    from scanpath_studio.ui import app, dataset_registry
    from tests.conftest import APP_SCRIPT, pin_view

    relative = "no_such_dir_ux184/PoTeC"
    full = dataset_registry.resolve_data_dir(relative)
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.session_state["data_source_choice"] = app.PUBLIC_DATASETS_CHOICE
    at.session_state["public_dataset_choice"] = "PoTeC — Potsdam Textbook Corpus"
    at.session_state["potec_dir"] = relative
    pin_view(at, VIEW_DATA)
    at.run()
    assert not at.exception, at.exception
    assert any(f"Full path: `{full}`" in str(c.value) for c in at.caption)
    assert any(f"saves it to `{full}`" in str(i.value) for i in at.info)
    assert any(f"Downloads to `{full}`" in str(m.value) for m in at.markdown)


POTEC_LABEL = "PoTeC — Potsdam Textbook Corpus"


@pytest.mark.timeout(240)
class TestAMissingCorpusShownAsTheDemo:
    """A corpus that isn't on disk is replaced by the bundled demo — and the page
    has to say *the demo* everywhere, not only in the notice. Otherwise, on a
    server that can't download it the picker would go on naming PoTeC, and on
    every install the demo's 2560×1440 text would be drawn on PoTeC's
    1680×1050 screen, cut off."""

    def _open_missing_potec(self, monkeypatch, tmp_path, *, local_fs: bool):
        from streamlit.testing.v1 import AppTest

        from scanpath_studio.ui import app, dataset_registry
        from tests.conftest import APP_SCRIPT

        monkeypatch.setenv(dataset_registry.LOCAL_FS_ENV, "1" if local_fs else "0")
        # A server reads the corpus from its configured root, not the box.
        monkeypatch.setenv(dataset_registry.DATA_ROOT_ENV, str(tmp_path))
        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.session_state["data_source_choice"] = app.PUBLIC_DATASETS_CHOICE
        at.session_state["public_dataset_choice"] = POTEC_LABEL
        at.session_state["potec_dir"] = str(tmp_path)  # empty → not on disk
        at.run()
        assert not at.exception, at.exception
        return at

    @staticmethod
    def _notice(at) -> str:
        return next(
            (
                str(m.value)
                for m in at.markdown
                if "isn't here yet" in str(m.value)
                or "opens in the desktop app" in str(m.value)
            ),
            "",
        )

    def test_a_server_that_cannot_download_switches_to_the_demo(
        self, monkeypatch, tmp_path
    ):
        from scanpath_studio.ui import app

        at = self._open_missing_potec(monkeypatch, tmp_path, local_fs=False)
        assert at.session_state["data_source_choice"] == app.DEMO_CHOICE
        picker = next(s for s in at.selectbox if s.key == "data_source_picker")
        assert picker.value == app.DEMO_CHOICE
        notice = self._notice(at)
        # Said as where the corpus opens, not as something that went wrong.
        assert "PoTeC" in notice and "opens in the desktop app" in notice
        assert "sample data is open in its place" in notice
        assert "isn't here yet" not in notice
        assert any(
            "/install/" in str(m.value) and "Install Scanpath Studio" in str(m.value)
            for m in at.markdown
        )
        assert at.session_state["global_canvas_width"] == 2560
        # The notice stays while the demo is open, until it is dismissed…
        at.run()
        assert self._notice(at)
        next(b for b in at.button if b.key == "dataset_unavailable_dismiss").click()
        at.run()
        assert not at.exception, at.exception
        assert not self._notice(at)

    def test_the_notice_goes_with_the_demo(self, monkeypatch, tmp_path):
        from scanpath_studio.ui import dataset_registry

        at = self._open_missing_potec(monkeypatch, tmp_path, local_fs=False)
        assert self._notice(at)
        at.session_state["data_source_choice"] = dataset_registry.MANUAL_SAMPLE_CHOICE
        at.run()
        assert not at.exception, at.exception
        assert not self._notice(at)

    def test_a_stand_in_is_drawn_on_the_demos_screen(self, monkeypatch, tmp_path):

        at = self._open_missing_potec(monkeypatch, tmp_path, local_fs=True)
        # Here it can be downloaded, so PoTeC stays selected with ⬇ Download now.
        assert at.session_state["data_source_choice"] == POTEC_LABEL
        assert "showing the sample data" in self._notice(at)
        assert (
            at.session_state["global_canvas_width"],
            at.session_state["global_canvas_height"],
        ) == (2560, 1440)
