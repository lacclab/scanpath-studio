"""Share links leave out the settings nobody changed (`link_defaults`)."""

from __future__ import annotations

from urllib.parse import parse_qsl

import pytest

from scanpath_studio import link_defaults, url_state
from scanpath_studio.constants import DEMO_CHOICE
from scanpath_studio.session_keys import SETUP_PARAMS, TRIAL_SUMMARY_FIELDS
from scanpath_studio.view_request import link_params
from tests import wire_golden as g


def _params(query: str) -> dict[str, str]:
    return dict(parse_qsl(query, keep_blank_values=True))


def _full_and_short(state) -> tuple[str, str]:
    with g.fake_streamlit() as fake:
        fake.session_state.update(state)
        full, _ = url_state._build_share_query(DEMO_CHOICE)
        short, _ = url_state.share_link_query(DEMO_CHOICE)
    return full, short


def _states() -> dict[str, dict]:
    from scanpath_studio import controls

    with g.fake_streamlit():
        fresh = controls.fresh_settings()
    return {
        "unchanged": fresh,
        "maximal": {**fresh, **g.maximal_link_state()},
        **{name: {**fresh, **s} for name, s in g.palette_link_states().items()},
    }


def test_the_latest_version_holds_todays_defaults():
    stored = link_defaults.merged(link_defaults.versions())
    today = g.current_link_defaults()
    stored["palettes"] = {k: v for k, v in stored["palettes"].items() if v}
    assert stored == today, (
        "A default changed. Run `uv run --extra test python "
        "scripts/capture_golden.py --link-defaults`."
    )


def test_every_released_version_is_still_stored():
    assert link_defaults.latest_version() >= g.released_link_defaults()


@pytest.mark.parametrize("name", list(_states()))
def test_a_short_link_reads_as_the_complete_one(name):
    full, short = _full_and_short(_states()[name])
    assert len(short) < len(full)
    read = dict(link_params(_params(short)))
    assert read.pop("defaults") == str(link_defaults.latest_version())
    complete = dict(link_params(_params(full)))
    assert read == complete
    assert g.differences(g.read_link(full), g.read_link(short)) == []


def test_an_unchanged_view_names_no_setting():
    _, short = _full_and_short(_states()["unchanged"])
    # The drift correction is gated, so a link always says what it is.
    gated = {"drift_correction", "drift_connectors"}
    assert set(_params(short)) - gated <= {"source", "setup_prov", "v", "defaults"}


def test_an_older_link_keeps_the_defaults_it_was_made_with(monkeypatch):
    first = link_defaults.versions()[0]
    later = {
        "settings": {"fixation_opacity": "0.4", "show_order": None},
        "palettes": {"High contrast": {"fixation_color": "#123456"}},
    }
    link_defaults.defaults_at.cache_clear()
    monkeypatch.setattr(link_defaults, "versions", lambda: (first, later))
    try:
        old = link_defaults.expand({"v": "2", "defaults": "1"})
        new = link_defaults.expand({"v": "2", "defaults": "2"})
        contrast = link_defaults.expand(
            {"v": "2", "defaults": "2", "palette": "High contrast"}
        )
        assert old["fixation_opacity"] == "0.7"
        assert old["show_order"] == "0"
        assert new["fixation_opacity"] == "0.4"
        assert "show_order" not in new
        assert contrast["fixation_color"] == "#123456"
        assert link_defaults.shorten("fixation_opacity=0.7&v=2") == (
            "fixation_opacity=0.7&v=2&defaults=2"
        )
    finally:
        link_defaults.defaults_at.cache_clear()


def test_a_link_without_defaults_is_read_as_written():
    assert link_params({"v": "2", "show_order": "1"}) == {"v": "2", "show_order": "1"}


def test_a_field_list_in_its_second_spelling_wins_over_the_default():
    read = link_params({"v": "2", "defaults": "1", "word_hover_fields_json": '["a,b"]'})
    assert "word_hover_fields" not in read


@pytest.mark.parametrize(
    ("value", "notice"),
    [("99999", "newer version"), ("abc", "invalid defaults="), ("0", "invalid")],
)
def test_unknown_defaults_are_reported_and_filled_from_the_latest(value, notice):
    with g.fake_streamlit() as fake:
        fake.query_params = {"v": "2", "source": "demo", "defaults": value}
        url_state.apply_url_preset()
        assert any(notice in note for note in fake.notes), fake.notes
        assert fake.session_state["global_fixation_opacity"] == 0.7


def test_the_summary_fields_are_named_once_they_differ_from_the_datasets_own():
    seeded = {TRIAL_SUMMARY_FIELDS: ["a", "b"], "_trial_summary_seeded": ["a", "b"]}
    _, untouched = _full_and_short(seeded)
    _, changed = _full_and_short({**seeded, TRIAL_SUMMARY_FIELDS: ["b", "a"]})
    assert "trial_summary_fields" not in _params(untouched)
    assert _params(changed)["trial_summary_fields"] == "b,a"


def test_saved_settings_stay_out_of_a_short_link_only():
    with g.fake_streamlit() as fake:
        fake.query_params = {"v": "2", "source": "demo"}
        assert url_state.link_protected_keys() == frozenset()
        fake.query_params["defaults"] = "1"
        kept_out = url_state.link_protected_keys()
        fake.query_params["compare"] = "p:t"
        comparing = url_state.link_protected_keys()
    assert {"global_heatmap_range", TRIAL_SUMMARY_FIELDS, "single_animate"} <= kept_out
    assert "single_compare_toggle" in kept_out
    assert not kept_out & {*SETUP_PARAMS.values(), "multi_n_cols"}
    assert "cmp1_fix_color" in comparing - kept_out


@pytest.fixture
def cache(tmp_path, monkeypatch):
    from scanpath_studio import persistence

    monkeypatch.setenv("SCANPATH_STUDIO_PERSIST", "1")
    monkeypatch.setattr(persistence, "state_directory", lambda: tmp_path)
    assert persistence.save_state(dict(SAVED), tmp_path)


SAVED = {"global_heatmap_range": [1.0, 2.0], "global_canvas_width": 1234}


def _visit(*, claimed: bool = True, held: tuple[str, ...] = ()) -> dict:
    from scanpath_studio import persistence

    session: dict = {}
    persistence.restore_local_state(
        session,
        "http://localhost",
        protect_view=lambda: claimed,
        protect_settings=frozenset(held),
    )
    return session


def _run_ends(session: dict) -> None:
    from scanpath_studio import persistence

    persistence.save_local_state(session, "http://localhost")


def test_the_recipients_saved_settings_do_not_restore_over_the_link(cache):
    session = _visit(held=("global_heatmap_range",))
    assert session["global_canvas_width"] == 1234
    assert "global_heatmap_range" not in session


def test_a_link_whose_dataset_is_missing_keeps_the_saved_view(cache):
    session = _visit(claimed=False, held=("global_heatmap_range",))
    assert list(session["global_heatmap_range"]) == [1.0, 2.0]


def test_a_visit_through_a_link_keeps_the_recipients_settings_saved(cache):
    session = _visit(held=("global_heatmap_range",))
    _run_ends(session)
    session["global_canvas_width"] = 999  # something else changes
    _run_ends(session)
    later = _visit()
    assert list(later["global_heatmap_range"]) == [1.0, 2.0]
    assert later["global_canvas_width"] == 999


def test_a_setting_changed_after_the_link_opened_is_saved(cache):
    session = _visit(held=("global_heatmap_range",))
    _run_ends(session)
    session["global_heatmap_range"] = [5.0, 6.0]
    _run_ends(session)
    del session["global_heatmap_range"]  # and put back to auto
    _run_ends(session)
    assert "global_heatmap_range" not in _visit()
