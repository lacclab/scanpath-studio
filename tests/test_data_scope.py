"""Data Management distinguishes filtered recordings from whole-dataset checks."""

from __future__ import annotations

import pytest

from scanpath_studio.dataio import trial_filters
from scanpath_studio.shared.icons import md_literal
from tests.conftest import APP_SCRIPT, editor_key, pin_data_view, pin_view

streamlit_testing = pytest.importorskip("streamlit.testing.v1")


def _captions(at, needle: str) -> list[str]:
    return [c.value for c in at.caption if needle in c.value]


@pytest.mark.timeout(240)
def test_the_data_page_names_the_scope_of_its_counts():
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.run(timeout=90)
    pin_data_view(at)
    at.run(timeout=90)
    assert not at.exception, at.exception

    assert not _captions(at, "whole dataset")
    assert not _captions(at, "before the trial filters")

    # Set on the Scanpath view, where the filter panel publishes the result
    # `app.main` filters with on the following run.
    pin_view(at, "Scanpath")
    at.run(timeout=90)
    at.session_state["filter_participants"] = ["l7_183"]
    at.run(timeout=90)
    pin_data_view(at)
    at.run(timeout=90)
    assert not at.exception, at.exception

    scope = "Scanpath filters include 12 of 24 trials."
    assert _captions(at, scope)
    assert "12 of 12" in at.button(key="data_inspect_fixations").label
    at.button(key="data_inspect_fixations").click()
    pin_data_view(at)
    at.run(timeout=90)
    assert not at.exception, at.exception
    captions = _captions(at, scope)
    assert len(captions) == 1 and md_literal("Participant: l7_183") in captions[0]
    assert {
        "Fixations",
        "Words",
        "Raw gaze samples",
        "Participants",
        "Trials",
        "Texts",
    } <= {h.value for h in at.subheader}

    pin_data_view(at, section="Dataset library")
    at.run(timeout=90)
    assert _captions(at, "Whole datasets, before the trial filters")


@pytest.mark.timeout(180)
def test_a_star_added_under_favorites_only_joins_the_pool():
    """The pool under an annotation filter is kept between reruns; a new star
    changes what the filter keeps, so the pool follows it."""
    from scanpath_studio import api

    words, fixations = api.load_sample_data(names="canonical")
    readings = [
        tuple(map(str, row))
        for row in api.list_trials(words, fixations)
        .iloc[:2, :2]
        .itertuples(index=False)
    ]
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.run(timeout=90)
    at.session_state["filter_favorites"] = True
    at.run(timeout=90)
    pin_data_view(at)
    at.run(timeout=90)
    assert _captions(at, "0 of 24 trials")
    for count, reading in enumerate(readings, start=1):
        stars = dict(at.session_state["trial_annotations"])
        stars[reading] = {"star": True, "tags": [], "note": ""}
        at.session_state["trial_annotations"] = stars
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, at.exception
        assert _captions(at, f"{count} of 24 trials"), [c.value for c in at.caption]


@pytest.mark.timeout(180)
def test_the_annotation_filter_keeps_its_copies_of_the_pool_only_while_on():
    from scanpath_studio import api
    from scanpath_studio.dataio import data

    words, fixations = api.load_sample_data(names="canonical")
    starred = tuple(map(str, api.list_trials(words, fixations).iloc[0, :2]))
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.session_state["trial_annotations"] = {
        starred: {"star": True, "tags": [], "note": ""}
    }
    at.run(timeout=90)

    def kept_after(favorites_only: bool) -> set[str]:
        # A filter set from outside its widget applies from the next run.
        at.session_state["filter_favorites"] = favorites_only
        at.run(timeout=90)
        at.run(timeout=90)
        assert not at.exception, at.exception
        store = at.session_state[data._FRAME_CACHE_KEY]
        return {slot for slot in trial_filters.ANNOTATION_FILTER_SLOTS if slot in store}

    assert kept_after(True) == set(trial_filters.ANNOTATION_FILTER_SLOTS)
    assert kept_after(False) == set()


@pytest.mark.timeout(180)
def test_compare_keeps_its_copies_of_b_pool_only_while_on():
    from scanpath_studio import api
    from scanpath_studio.dataio import data
    from scanpath_studio.ui import tabs

    words, fixations = api.load_sample_data(names="canonical")
    readings = api.list_trials(words, fixations).iloc[:2, :2]
    stars = {
        tuple(map(str, row)): {"star": True, "tags": [], "note": ""}
        for row in readings.itertuples(index=False)
    }
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.session_state["trial_annotations"] = stars
    at.session_state["single_compare_toggle"] = True
    at.run(timeout=90)

    def kept() -> set[str]:
        store = at.session_state[data._FRAME_CACHE_KEY]
        return {slot for slot in tabs.COMPARE_NARROWING_SLOTS if slot in store}

    at.session_state["cmpfilter_favorites"] = True
    at.run(timeout=90)
    at.run(timeout=90)
    assert not at.exception, at.exception
    assert {"cmp_annotation_filter", "cmp_annotation_filter_readings"} <= kept()
    at.session_state["single_compare_toggle"] = False
    at.run(timeout=90)
    assert not at.exception, at.exception
    assert kept() == set()


@pytest.mark.timeout(180)
def test_empty_trial_filters_leave_the_dataset_open_for_inspection():
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.run(timeout=90)
    at.session_state["filter_favorites"] = True
    at.run(timeout=90)
    pin_data_view(at)
    at.run(timeout=90)
    assert not at.exception, at.exception
    assert _captions(at, "0 of 24 trials")
    assert {m.label: m.value for m in at.metric}["Trials"] == "0"
    at.segmented_control(key=editor_key(at, "data_inspection_panel")).set_value(
        "Data checks"
    )
    pin_data_view(at)
    at.run(timeout=90)
    assert not at.exception, at.exception
    assert any("Compare with planned trials" in e.label for e in at.expander)
    assert not at.button(key="data_edit_current").disabled


class TestDatasetTableScopeNote:
    def test_nothing_to_say_when_the_row_and_stats_agree(self):
        from scanpath_studio.ui.app import dataset_table_scope_note

        assert dataset_table_scope_note(filtered=False, stand_in_for=None) is None

    def test_a_filter_alone(self):
        from scanpath_studio.ui.app import dataset_table_scope_note

        note = dataset_table_scope_note(filtered=True, stand_in_for=None)
        assert note.startswith("Whole datasets, before the trial filters")

    def test_the_stand_in_is_named_with_or_without_a_filter(self):
        from scanpath_studio.ui.app import dataset_table_scope_note

        bare = dataset_table_scope_note(filtered=False, stand_in_for="PoTeC")
        assert bare == (
            "Rows count whole datasets. PoTeC isn't loaded, so Overview "
            "counts the sample data shown in its place."
        )
        both = dataset_table_scope_note(filtered=True, stand_in_for="PoTeC")
        assert both.endswith("in its place, narrowed by the trial filters.")


@pytest.mark.timeout(180)
def test_the_table_says_when_stats_counts_the_demo_standing_in(monkeypatch):
    """A corpus that isn't on disk: its row keeps its published counts while
    Stats counts the sample data shown in its place — the note says so even
    with no filter on."""
    from scanpath_studio.dataio import potec

    monkeypatch.setattr(potec, "potec_present", lambda root: False)
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT)
    at.session_state["data_source_choice"] = "PoTeC — Potsdam Textbook Corpus"
    pin_data_view(at, section="Dataset library")
    at.run(timeout=90)
    assert not at.exception, at.exception
    notes = _captions(at, "counts the sample data shown in its place.")
    assert len(notes) == 1, notes
    assert "isn't loaded" in notes[0]
