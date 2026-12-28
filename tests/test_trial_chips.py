"""The trial-condition chip strip above the scanpath.

The computed stats (reading time, the counts) are ordinary chips beside the
conditions rather than behind a **Summary stats** popover, where the two numbers
most often wanted would cost a click; the picker offers them alongside every
other field.
"""

from __future__ import annotations

import pytest

from scanpath_studio.dataio.data_fields import TableKind
from tests.conftest import editor_key

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


def test_two_summary_fields_are_chips_by_default():
    from scanpath_studio.ui.trial_filters_ui import (
        _CHIP_DEFAULT_SUMMARY,
        SUMMARY_CHIP_FIELDS,
        _default_chip_fields,
    )

    available = list(SUMMARY_CHIP_FIELDS) + ["participant_id"]
    shown = _default_chip_fields(available, None)

    assert "@reading_time_s" in shown
    assert "@fixation_count" in shown
    # The other two are offered like any other field, not shown by default —
    # four computed chips crowd out the conditions beside them.
    assert "@word_count" not in shown
    assert "@in_text_fixations" not in shown
    # The gaze-sample count is a default too — drawn only for a trial
    # that has samples, so a fixation trial without them still shows two.
    assert "@gaze_sample_count" in shown
    assert set(_CHIP_DEFAULT_SUMMARY) == {
        "@reading_time_s",
        "@trial_duration_s",
        "@fixation_count",
        "@gaze_sample_count",
    }


def test_trial_duration_is_onset_to_offset_and_named_apart_from_fixation_time():
    """Two different numbers never share the name "reading time"."""
    import pandas as pd

    from scanpath_studio.ui import tabs
    from scanpath_studio.ui.trial_filters_ui import SUMMARY_CHIP_FIELDS

    fixations = pd.DataFrame(
        {"timestamp_ms": [1000.0, 1300.0, 2000.0], "duration_ms": [200.0, 250.0, 300.0]}
    )
    rows = {
        r["Field"]: r["Value"] for r in tabs._summary_rows(pd.DataFrame(), fixations)
    }
    assert rows[SUMMARY_CHIP_FIELDS["@reading_time_s"]] == "0.8"  # 750 ms summed
    assert rows[SUMMARY_CHIP_FIELDS["@trial_duration_s"]] == "1.3"  # 1000 → 2300
    assert SUMMARY_CHIP_FIELDS["@reading_time_s"] == "Total fixation time (s)"
    assert not any("reading time" in v.lower() for v in SUMMARY_CHIP_FIELDS.values())
    # No timestamps, no duration chip.
    no_clock = tabs._summary_rows(pd.DataFrame(), fixations[["duration_ms"]])
    assert "Trial duration (s)" not in {r["Field"] for r in no_clock}


def _unclocked_fixations(n: int = 300):
    """A PoTeC-shaped trial: durations and no onset column, so normalization
    numbers the fixations 0, 1, 2, … and marks those numbers made up."""
    import pandas as pd

    from scanpath_studio.dataio import data

    raw = pd.DataFrame(
        {
            "participant_id": ["p1"] * n,
            "trial_id": ["t1"] * n,
            "x": [100.0 + i for i in range(n)],
            "y": [50.0] * n,
            "duration_ms": [200.0] * n,
        }
    )
    schema = data.propose_fixation_schema(raw)
    assert not schema.get("timestamp")
    fixations = data.normalize(TableKind.FIXATIONS, raw, schema).frame
    assert data.timestamps_synthesized(fixations)
    return fixations


def test_numbered_fixations_have_no_trial_duration():
    """Without recorded onsets there is no trial duration to show: PoTeC's
    made-up 0, 1, 2, … onsets taken for milliseconds would read *Total
    fixation time 103.5 · Trial duration 1.0*."""
    import pandas as pd

    from scanpath_studio.ui import tabs
    from scanpath_studio.ui.trial_filters_ui import SUMMARY_CHIP_FIELDS

    fixations = _unclocked_fixations()
    rows = {
        r["Field"]: r["Value"] for r in tabs._summary_rows(pd.DataFrame(), fixations)
    }
    assert rows[SUMMARY_CHIP_FIELDS["@reading_time_s"]] == "60.0"
    assert SUMMARY_CHIP_FIELDS["@trial_duration_s"] not in rows
    assert tabs._trial_duration_ms(fixations) is None


def test_onsets_too_close_for_their_durations_are_not_a_trial_duration():
    """A column of fixation numbers mapped as the onset fails the replay's own
    test (the span can't be shorter than the fixations in it), so the chip
    does not quote it either."""
    import pandas as pd

    from scanpath_studio.ui import tabs

    fixations = pd.DataFrame(
        {"timestamp_ms": [0.0, 1.0, 2.0], "duration_ms": [200.0, 250.0, 300.0]}
    )
    assert tabs._trial_duration_ms(fixations) is None
    # Recorded onsets, unsorted: still onset of the first → end of the last.
    recorded = pd.DataFrame(
        {"timestamp_ms": [2000.0, 1000.0, 1300.0], "duration_ms": [300.0, 200, 250]}
    )
    assert tabs._trial_duration_ms(recorded) == pytest.approx(1300.0)


def test_the_replay_names_a_span_without_onsets_for_what_it_is():
    """Without onsets the replay lays the fixations end to end; that span is
    the summed fixation time, so neither the Animate box nor the replay's
    readout calls it the trial's duration (*Trial duration: 103.5s*)."""
    import pandas as pd

    from scanpath_studio.figures.plots import (
        animation_timeline_summary,
        make_scanpath_animation,
    )
    from scanpath_studio.ui import tabs

    unclocked = _unclocked_fixations(5)
    summary = animation_timeline_summary([unclocked], 1.0)
    assert summary["recorded_clock"] is False
    assert summary["reading_span_ms"] == pytest.approx(1000.0)
    text = tabs._replay_span_text({"": summary})
    assert text.startswith("Estimated time 1.0 s")
    assert "Trial" not in text and "back to back" in text

    clocked = unclocked.assign(timestamp_ms=[0.0, 300.0, 600.0, 900.0, 1200.0]).drop(
        columns="_timestamp_synthesized"
    )
    recorded = animation_timeline_summary([clocked], 1.0)
    assert recorded["recorded_clock"] is True
    assert tabs._replay_span_text({"": recorded}) == "Trial 1.4 s"
    # A co-animation of one of each names each side's span.
    mixed = tabs._replay_span_text({"A": recorded, "B": summary})
    assert mixed == "**A** trial 1.4 s · **B** estimated time 1.0 s"
    assert tabs._replay_span_text({"A": summary, "B": summary}).startswith(
        "Estimated time **A** 1.0 s · **B** 1.0 s"
    )

    words = pd.DataFrame(
        {
            "participant_id": ["p1"],
            "trial_id": ["t1"],
            "word_id": [1],
            "text": ["word"],
            "x": [90.0],
            "y": [40.0],
            "width": [400.0],
            "height": [20.0],
        }
    )
    common = dict(canvas_width=800, canvas_height=600, base_font_size=12)
    fig = make_scanpath_animation(words, unclocked, estimate_onsets=True, **common)
    assert fig.layout.sliders[0].currentvalue.prefix == "Estimated time "
    fig = make_scanpath_animation(words, clocked, **common)
    assert fig.layout.sliders[0].currentvalue.prefix == "Trial time "


def test_every_summary_field_is_still_pickable():
    """Dropping two from the default must not drop them from the picker."""
    import pandas as pd

    from scanpath_studio.ui.trial_filters_ui import (
        SUMMARY_CHIP_FIELDS,
        _chip_field_options,
    )

    options = _chip_field_options(pd.DataFrame(), pd.DataFrame(), set())
    for key in SUMMARY_CHIP_FIELDS:
        assert key in options, key


def test_a_summary_field_renders_as_a_column_not_a_popover(monkeypatch):
    """The chip table gives a computed field a column exactly as it does a data
    column, and returns the chips it drew (for their right-click menus), not
    rows for a popover to show."""
    import pandas as pd

    from scanpath_studio.ui import tabs

    written: list[str] = []
    monkeypatch.setattr(
        tabs.st, "markdown", lambda body, **kw: written.append(str(body))
    )
    monkeypatch.setattr(
        tabs,
        "_summary_rows",
        lambda w, f, g=None, **_kw: [
            {"Field": "Total fixation time (s)", "Value": "12.3"},
            {"Field": "Number of fixations", "Value": "154"},
        ],
    )

    result = tabs._render_trial_condition_chips(
        pd.DataFrame(),
        pd.DataFrame(),
        "p1",
        ["@reading_time_s", "@fixation_count"],
    )

    assert [entry.col for entry in result] == ["@reading_time_s", "@fixation_count"]
    table = " ".join(written)
    assert ">Total fixation time (s)</th>" in table and ">12.3</td>" in table
    assert ">Number of fixations</th>" in table and ">154</td>" in table


def test_the_summary_stats_popover_is_gone():
    from scanpath_studio.ui import tabs

    assert not hasattr(tabs, "_render_trial_details_popover")


@pytest.mark.timeout(180)
def test_the_picker_says_where_the_colours_are():
    """The per-chip colour pickers sit *below* the two drag buckets, off-screen
    until you scroll — so the caption over the buckets points at them."""
    from streamlit.testing.v1 import AppTest

    from tests.conftest import APP_SCRIPT, find_keyed, page_nodes

    at = AppTest.from_file(APP_SCRIPT, default_timeout=150)
    at.session_state["tour_seen"] = True
    at.run()
    assert not at.exception, at.exception
    menu, _ = find_keyed(at, "iconpop_chip_fields")
    drawn = [
        ("caption", str(node.value))
        if node.type == "caption"
        else ("key", str(getattr(node, "key", None) or ""))
        for node, _ in page_nodes(menu)
    ]
    said = [i for i, (kind, text) in enumerate(drawn) if kind == "caption"]
    buckets = [
        i for i, (_, key) in enumerate(drawn) if key.startswith("trial_chip_sort_")
    ]
    colours = [
        i for i, (_, key) in enumerate(drawn) if key.startswith("trial_chip_color_")
    ]
    pointer = [i for i in said if drawn[i][1].endswith("colors below the list.")]
    assert pointer and buckets and colours
    assert pointer[0] < buckets[0] < colours[0]


def test_a_cropped_figure_says_it_is_cropped():
    """A figure cropped to its data shows part of the screen, and says so; the
    full screen hides nothing, so it carries no note."""
    from scanpath_studio.ui import tabs

    note = tabs._full_screen_note({"fit_to_monitor": False}, 2560, 1440)
    assert note.startswith("Cropped to the data") and "2560×1440" in note
    assert "Crop to data" in note
    assert tabs._full_screen_note({"fit_to_monitor": True}, 2560, 1440) == ""
    assert tabs._full_screen_note({"fit_to_monitor": False}, None, None) == ""


def test_the_chip_editor_offers_each_role_once():
    """No second "Trial (unique_trial_id)" beside "Trial"."""
    import pandas as pd

    from scanpath_studio.ui import trial_filters_ui

    fixations = pd.DataFrame(
        {
            "participant_id": ["p1"],
            "trial_id": ["t1"],
            "unique_trial_id": ["t1"],
            "text_id": ["a"],
            "unique_text_id": ["a"],
            "cond": ["x"],
        }
    )
    level = set(fixations.columns)
    options = trial_filters_ui._chip_field_options(fixations, fixations, level)
    assert options.count("trial_id") + options.count("unique_trial_id") == 1
    assert options.count("text_id") + options.count("unique_text_id") == 1
    assert "cond" in options


def test_hiding_the_chips_keeps_their_fields():
    """The ✏️ menu's switch hides the chip table and keeps the field
    selection, so showing it again brings back the same row."""
    from pathlib import Path

    app = Path(__file__).resolve().parents[1] / "streamlit_app.py"
    at = AppTest.from_file(str(app), default_timeout=60)
    at.session_state["data_source_choice"] = "Synthetic test trial"
    at.run()
    assert not at.exception, at.exception

    def table_drawn() -> bool:
        return any('class="sps-chip-table-wrap"' in m.value for m in at.markdown)

    assert table_drawn()
    fields = list(at.session_state["trial_chip_fields"])
    at.toggle(key=editor_key(at, "single_show_chips")).set_value(False).run()
    assert not table_drawn()
    assert list(at.session_state["trial_chip_fields"]) == fields
    at.toggle(key=editor_key(at, "single_show_chips")).set_value(True).run()
    assert table_drawn()


@pytest.mark.timeout(400)
@pytest.mark.parametrize(
    ("param", "value", "shown"),
    [
        (
            "trial_summary_fields",
            "participant_id,@fixation_count",
            ["participant_id", "@fixation_count"],
        ),
        ("trial_summary_fields_json", "[]", []),
    ],
)
def test_a_link_picks_the_trial_summary_and_share_keeps_it(param, value, shown):
    """The ✏️ menu's *Shown* fields travel in the link, in their order; a
    figure made for a paper can hide the summary the app shows by default."""
    from urllib.parse import parse_qs

    from scanpath_studio.shared.session_keys import TRIAL_SUMMARY_FIELDS
    from scanpath_studio.ui import tabs
    from tests.conftest import APP_SCRIPT, SUBTAB_KEY

    at = AppTest.from_file(APP_SCRIPT, default_timeout=240)
    at.query_params[param] = value
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state[TRIAL_SUMMARY_FIELDS] == shown
    at.session_state[SUBTAB_KEY] = tabs.SUBTAB_SHARE
    at.run()
    query, _caveats = at.session_state["_share_query_current"]
    assert parse_qs(query, keep_blank_values=True).get(param) == [value]
