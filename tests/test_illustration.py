import plotly.graph_objects as go
import pytest

from scanpath_studio.analysis.illustration import (
    illustration_reasons,
    resolve_label_reasons,
)
from scanpath_studio.figures.plots import add_illustration_label
from scanpath_studio.shared.constants import (
    AUTHOR_CHOICE,
    EXAMPLE_CHOICE,
    GENERATED_SOURCES,
    MANUAL_SAMPLE_CHOICES,
    SYNTHETIC_CHOICE,
)


def test_substantive_transformations_trigger_label_but_cosmetics_do_not():
    assert illustration_reasons({"fixation_color": "#ff00ff"}) == []
    assert illustration_reasons({"fixation_snap_to_line": True}) == [
        "fixations snapped to lines"
    ]
    assert "schematic saccade arcs" in illustration_reasons(
        {"saccade_render_mode": "Arc"}
    )
    assert "some fixations hidden" in illustration_reasons(
        {"fixation_flags": {"short": {"mode": "Hide"}}}
    )


def test_the_snap_and_the_arcs_count_only_on_a_layer_that_is_drawn():
    """With the Fixations layer off the snap moves nothing, and with the
    Saccades layer off the arcs bend nothing — so neither labels the figure."""
    snap_and_arc = {"fixation_snap_to_line": True, "saccade_render_mode": "Arc"}
    assert illustration_reasons({**snap_and_arc, "show_fixations": False}) == [
        "schematic saccade arcs"
    ]
    assert illustration_reasons({**snap_and_arc, "show_saccades": False}) == [
        "fixations snapped to lines"
    ]
    assert (
        illustration_reasons(
            {**snap_and_arc, "show_fixations": False, "show_saccades": False}
        )
        == []
    )


def test_the_replay_and_the_comparison_draw_neither():
    """Only the static figure draws the snap or the arcs."""
    snap_and_arc = {"fixation_snap_to_line": True, "saccade_render_mode": "Arc"}
    assert illustration_reasons(snap_and_arc, static=False) == []
    # Other reasons still count there.
    assert illustration_reasons(
        {**snap_and_arc, "playback_speed": 2.0}, static=False
    ) == ["playback speed ×2"]


def test_the_api_does_not_label_a_snap_with_the_fixations_off():
    from scanpath_studio import api

    words, fixations = api.load_sample_data(names="canonical")
    pid, tid = api.list_trials(words, fixations).iloc[0]
    hidden = api.plot_scanpath(
        words, fixations, pid, tid, show_fixations=False, fixation_snap_to_line=True
    )
    shown = api.plot_scanpath(words, fixations, pid, tid, fixation_snap_to_line=True)
    assert "illustration_reasons" not in (hidden.layout.meta or {})
    assert shown.layout.meta["illustration_reasons"] == ["fixations snapped to lines"]
    # The saccades run between the recorded positions, as without the snap.
    plain = api.plot_scanpath(words, fixations, pid, tid, show_fixations=False)
    saccades = [
        next(t for t in fig.data if t.name == "saccades") for fig in (hidden, plain)
    ]
    assert list(saccades[0].y) == list(saccades[1].y)


def test_the_apps_generated_datasets_are_its_own_made_up_ones():
    assert {
        SYNTHETIC_CHOICE,
        EXAMPLE_CHOICE,
        AUTHOR_CHOICE,
        *MANUAL_SAMPLE_CHOICES,
    } == GENERATED_SOURCES


@pytest.mark.parametrize("source", sorted(GENERATED_SOURCES))
def test_a_generated_dataset_is_labelled_synthetic(source):
    assert illustration_reasons({}, data_source=source) == ["synthetic data"]


def test_a_users_dataset_named_synthetic_is_not():
    assert illustration_reasons({}, data_source="My synthetic study") == []


def test_manual_label_override():
    assert resolve_label_reasons("Hide", ["fixation subset"]) == []
    assert resolve_label_reasons("Show", []) == ["manual label"]


def test_illustration_label_is_exported_as_annotation_and_metadata():
    fig = add_illustration_label(go.Figure(), ["schematic saccade arcs"])
    assert fig.layout.annotations[0].text.startswith("Illustration ·")
    assert fig.layout.meta["illustration"] is True
    assert fig.layout.meta["illustration_reasons"] == ["schematic saccade arcs"]


def test_custom_text_replaces_the_wording_but_keeps_the_reasons():
    fig = add_illustration_label(go.Figure(), ["snapped fixations"], text="Schematic")
    assert [a.text for a in fig.layout.annotations] == ["Schematic"]
    assert fig.layout.meta["illustration_reasons"] == ["snapped fixations"]


def test_blank_text_keeps_the_automatic_wording():
    fig = add_illustration_label(go.Figure(), ["snapped fixations"], text="  ")
    assert fig.layout.annotations[0].text == "Illustration · snapped fixations"


def test_the_api_draws_the_custom_text():
    from scanpath_studio import api

    words, fixations = api.load_sample_data(names="canonical")
    pid, tid = api.list_trials(words, fixations).iloc[0]
    fig = api.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        illustration_label="show",
        illustration_text="Schematic",
    )
    assert "Schematic" in [a.text for a in fig.layout.annotations]


def test_the_api_illustration_preset_is_the_apps_illustration_view():
    """``illustration=True`` (the API, `render --illustration`, `app_link`)
    sets what picking *Illustration* in the app sets, over the same defaults."""
    from scanpath_studio.api import ILLUSTRATION_PRESET
    from scanpath_studio.figures.presets import VIEW_SETTINGS
    from scanpath_studio.figures.view_links import options_state
    from scanpath_studio.ui.controls import _VIZ_WIDGET_DEFAULTS

    raw_gaze_layer = "global_show_raw_gaze"
    api_state = options_state(ILLUSTRATION_PRESET)
    app_view = VIEW_SETTINGS["illustration"]
    app_state = {**_VIZ_WIDGET_DEFAULTS, **app_view}
    # The raw-gaze layer follows the data, in the app (`seed_raw_gaze_default`)
    # as in the API (`illustration_shows_raw_gaze`), so a link leaves it out.
    assert raw_gaze_layer not in api_state
    assert set(app_view) - {raw_gaze_layer} <= set(api_state)
    assert {key: app_state[key] for key in api_state} == api_state


def test_arc_room_above_the_screen_is_recorded_for_the_window_fit():
    """The Arc saccades' room above the screen grows the figure's height and
    is stamped on it, so the app fits the window by the rest of the height:
    Illustration keeps the width and scale of the same screen without arcs."""
    from scanpath_studio import api
    from scanpath_studio.figures.plots import ARC_HEADROOM_META
    from scanpath_studio.ui import tabs

    words, fixations = api.load_sample_data(names="canonical")
    pid, tid = api.list_trials(words, fixations).iloc[0]
    plain = api.plot_scanpath(words, fixations, pid, tid, screen="Paragraph")
    arcs = api.plot_scanpath(
        words, fixations, pid, tid, screen="Paragraph", illustration=True
    )
    headroom = arcs.layout.meta[ARC_HEADROOM_META]
    assert headroom > 0
    assert arcs.layout.width == plain.layout.width
    assert arcs.layout.height - headroom == plain.layout.height
    assert ARC_HEADROOM_META not in (plain.layout.meta or {})
    assert tabs._arc_headroom_px(arcs) == headroom
    assert tabs._arc_headroom_px(plain) == 0
    html, _ = tabs._true_scale_html(
        "<div></div>",
        key="k",
        width=arcs.layout.width,
        height=arcs.layout.height,
        max_height=None,
        zoomable=True,
        fit_window=True,
        headroom=headroom,
    )
    assert f"var FIT_H = H - {headroom};" in html
