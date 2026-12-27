"""Recording setup's *Colors* question: the text and background colors the
stimulus was shown in.

A dataset that records them opens its figures in them, on the terms its font
has: they are that dataset's alone, a figure can depart from them, and a preset,
a palette or *Reset* comes back to them. One that records none changes nothing.
"""

from __future__ import annotations

import pandas as pd
import pytest

from scanpath_studio.dataio.experimental_setup import SetupSnapshot
from scanpath_studio.shared.constants import DEMO_CHOICE

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

GRAY_ON_BLACK = SetupSnapshot(text_color="#cccccc", background_color="#000000")


class TestTheSnapshot:
    def test_colors_survive_a_round_trip(self):
        assert SetupSnapshot.from_dict(GRAY_ON_BLACK.to_dict()) == GRAY_ON_BLACK

    def test_a_setup_without_colors_says_nothing_about_them(self):
        assert not {"text_color", "background_color"} & SetupSnapshot().to_dict().keys()

    @pytest.mark.parametrize("bad", ["white", "#fff", "", 3, None])
    def test_an_unreadable_color_is_left_out(self, bad):
        payload = {"text_color": bad, "background_color": "#000000"}
        snapshot = SetupSnapshot.from_dict(payload)
        assert (snapshot.text_color, snapshot.background_color) == (None, None)

    def test_a_script_is_told_about_a_bad_color(self):
        with pytest.raises(ValueError, match="background_color='white'"):
            SetupSnapshot(text_color="#000000", background_color="white")

    @pytest.mark.parametrize("name", ["text_color", "background_color"])
    def test_one_color_alone_is_refused(self, name):
        """The figure's own black text would vanish on a lone black background."""
        with pytest.raises(ValueError, match="together"):
            SetupSnapshot(**{name: "#000000"})


def _setup_app():
    import streamlit as st

    from scanpath_studio.ui.wizard import wizard_setup_step

    snapshot = wizard_setup_step(
        st.container(), None, None, has_boxes=True, estimate=lambda: (1920, 1080)
    )
    st.session_state["_colors"] = (snapshot.text_color, snapshot.background_color)


def _run(**state):
    at = AppTest.from_function(_setup_app)
    for key, value in state.items():
        at.session_state[key] = value
    at.run(timeout=30)
    assert not at.exception, at.exception
    return at


class TestTheForm:
    def test_it_starts_on_not_sure(self):
        assert _run().session_state["_colors"] == (None, None)

    def test_known_colors_are_recorded(self):
        at = _run(wizard_setup_colors_mode="I know the colors")
        assert at.session_state["_colors"] == ("#000000", "#ffffff")
        at.color_picker[1].set_value("#123456").run(timeout=30)
        assert at.session_state["_colors"] == ("#000000", "#123456")

    def test_it_points_to_the_stimulus_images(self):
        assert any("stimulus images" in c.value for c in _run().caption)

    def test_a_setup_file_answers_it(self):
        def restored():
            import streamlit as st

            from scanpath_studio.ui import wizard

            wizard._apply_restored_setup(wizard._restored_setup_snapshot())
            snapshot = wizard.wizard_setup_step(
                st.container(), None, None, has_boxes=True, estimate=lambda: (9, 9)
            )
            st.session_state["_colors"] = (
                snapshot.text_color,
                snapshot.background_color,
            )

        at = AppTest.from_function(restored)
        at.session_state["_wizard_restored_setup"] = GRAY_ON_BLACK.to_dict()
        at.run(timeout=30)
        assert not at.exception, at.exception
        assert at.session_state["_colors"] == ("#cccccc", "#000000")


@pytest.fixture
def session():
    import streamlit as st

    st.session_state.clear()
    st.session_state["_datasets"] = {
        "Dark": {"setup": GRAY_ON_BLACK.to_dict()},
        "Plain": {"setup": SetupSnapshot().to_dict()},
    }
    yield st.session_state
    st.session_state.clear()


def _open(choice):
    import streamlit as st

    from scanpath_studio.ui import app

    st.session_state["data_source_choice"] = choice
    empty = pd.DataFrame({"participant_id": [], "trial_id": []})
    return app.seed_canvas_state(empty, empty, data_choice=choice)


def _colors(session):
    from scanpath_studio.figures.rail_settings import resolved_background_color

    return session["global_text_color"], resolved_background_color(session)


class TestTheFigure:
    def test_the_dataset_opens_in_its_colors_and_leaves_them_behind(self, session):
        _open(DEMO_CHOICE)
        _open("Dark")
        assert _colors(session) == ("#cccccc", "#000000")
        _open(DEMO_CHOICE)
        assert _colors(session) == ("#000000", "#ffffff")

    def test_a_dataset_without_colors_keeps_the_figures_own(self, session):
        _open(DEMO_CHOICE)
        session["global_bg_choice"] = "Gray"
        _open("Plain")
        assert _colors(session) == ("#000000", "#bdbdbd")

    def test_a_change_on_the_figure_sticks(self, session):
        _open("Dark")
        session["global_text_color"] = "#ff0000"
        _open("Dark")
        assert _colors(session) == ("#ff0000", "#000000")

    @pytest.mark.parametrize("color", ["#000000", "#123456"])
    def test_no_longer_recording_them_gives_the_figures_own_back(self, session, color):
        from scanpath_studio.ui import dataset_setup

        session["_datasets"]["Dark"]["setup"]["background_color"] = color
        _open(DEMO_CHOICE)
        _open("Dark")
        assert _colors(session) == ("#cccccc", color)
        session["_datasets"]["Dark"] = {"setup": SetupSnapshot().to_dict()}
        dataset_setup.apply_dataset_values(
            "Dark", dataset_setup.upload_setup_values("Dark")
        )
        _open("Dark")
        assert _colors(session) == ("#000000", "#ffffff")

    def test_reset_and_presets_come_back_to_the_datasets_setup(self, session):
        from scanpath_studio.ui import controls

        session["_datasets"]["Dark"]["setup"]["font_family"] = "'Arial', sans-serif"
        _open("Dark")
        for clear in (
            controls.reset_viz_settings,
            lambda: controls._apply_view_preset("heatmap", built_in=True),
        ):
            session["global_text_color"] = "#ff0000"
            session["global_font_family"] = "monospace"
            clear()
            _open("Dark")
            assert _colors(session) == ("#cccccc", "#000000")
            assert session["global_font_family"] == "'Arial', sans-serif"

    def test_a_palette_keeps_the_text_readable(self, session):
        """A palette's black text would vanish on the dataset's background, and the
        dataset's own color is no departure from the palette."""
        from scanpath_studio.ui import controls

        _open("Dark")
        for palette in ("High contrast", "Print / grayscale"):
            controls.apply_palette(palette)
            assert _colors(session) == ("#cccccc", "#000000")
            assert controls._active_palette() == palette

    def test_a_built_in_datasets_saved_setup_survives_reset(self, session):
        from scanpath_studio.ui import controls, dataset_setup

        _open(DEMO_CHOICE)
        saved = SetupSnapshot(
            canvas_width=1024,
            canvas_height=768,
            text_color="#000000",
            background_color="#808080",
        )
        dataset_setup.save_dataset_setup_override(DEMO_CHOICE, saved.to_dict())
        controls.reset_viz_settings()
        _open(DEMO_CHOICE)
        assert session["global_canvas_width"] == 1024
        assert _colors(session) == ("#000000", "#808080")

    def test_a_link_keeps_its_colors_over_the_last_open_datasets(self, session):
        """The recovery cache can bring back "Dark is open" under a link to another
        dataset: leaving Dark must not undo what the link just set."""
        from scanpath_studio.ui import url_state

        _open(DEMO_CHOICE)
        _open("Dark")
        session.update(
            {
                "global_text_color": "#ff0000",
                "global_bg_choice": "Gray",
                url_state.LINK_SETUP_STATE_KEY: {
                    "choice": DEMO_CHOICE,
                    "keys": ["global_text_color", "global_bg_choice"],
                },
            }
        )
        _open(DEMO_CHOICE)
        assert _colors(session) == ("#ff0000", "#bdbdbd")

    @pytest.mark.parametrize("act", ["reset", "saved preset", "palette"])
    def test_nothing_done_on_it_reaches_the_next_dataset(self, session, act):
        """Its screen, font and colors are its own, also once a preset saved on
        it, which holds them all, was applied."""
        from scanpath_studio.shared.constants import SETUP_OVERRIDE_SESSION_KEYS
        from scanpath_studio.ui import controls

        session["_datasets"]["Dark"]["setup"].update(
            canvas_width=1024,
            canvas_height=768,
            monitor_width_mm=300.0,
            viewing_distance_mm=600.0,
            base_font_size=30,
            font_family="'Arial', sans-serif",
        )
        _open(DEMO_CHOICE)
        session["global_text_color"] = "#ff0000"
        before = {key: session.get(key) for key in SETUP_OVERRIDE_SESSION_KEYS}
        _open("Dark")
        if act == "reset":
            controls.reset_viz_settings()
        elif act == "palette":
            controls.apply_palette("Print / grayscale")
        else:
            session[controls.DESIGN_PRESETS_KEY] = {
                "mine": controls._capture_quick_view_state()
            }
            controls._apply_view_preset("mine")
        _open("Dark")
        assert _colors(session) == ("#cccccc", "#000000")
        _open(DEMO_CHOICE)
        after = {key: session.get(key) for key in SETUP_OVERRIDE_SESSION_KEYS}
        assert after == before

    def test_a_view_tile_never_mixes_the_two_colors(self, session):
        """A tile keeps the palette's colors, but the text goes with the
        background it brings back."""
        from scanpath_studio.ui import controls

        _open("Dark")
        session["global_text_color"] = "#000000"
        session["global_bg_choice"] = "White"
        controls._apply_view_preset(
            "heatmap", keep=("global_text_color",), built_in=True
        )
        _open("Dark")
        assert _colors(session) == ("#cccccc", "#000000")

    def test_code_that_opens_the_app_names_a_return_to_black_on_white(self, session):
        """The dataset opens in its own colors, so the app's defaults are a
        change on it."""
        from scanpath_studio.ui import url_state

        _open("Dark")
        session["global_text_color"] = "#000000"
        session["global_bg_choice"] = "White"
        options = url_state._app_code_options(explicit=False)
        assert (options["text_color"], options["background_color"]) == (
            "#000000",
            "#ffffff",
        )


@pytest.mark.parametrize(
    ("background", "font_color", "drawn"),
    [
        ("#ffffff", None, None),
        ("#bdbdbd", None, None),
        ("#000000", None, "#f2f2f2"),
        ("#1a2b3c", None, "#f2f2f2"),
        ("#000000", "#ffcc00", "#ffcc00"),
    ],
)
def test_the_figures_own_text_is_light_on_a_dark_background(
    background, font_color, drawn
):
    from scanpath_studio import api
    from scanpath_studio.dataio.synthetic import load_synthetic_data

    words, fixations = load_synthetic_data()
    options = {} if font_color is None else {"font_color": font_color}
    fig = api.plot_scanpath(words, fixations, background_color=background, **options)
    assert fig.layout.font.color == drawn


@pytest.mark.parametrize(
    ("background", "panel", "readout"),
    [("#ffffff", "rgba(255,255,255,", "#444"), ("#000000", "rgba(0,0,0,", "#f2f2f2")],
)
def test_text_over_the_plot_stays_readable(background, panel, readout):
    """A moved legend and a replay's legend sit on a panel that suits their text,
    and the replay's time is legible."""
    from scanpath_studio import api
    from scanpath_studio.dataio.synthetic import load_synthetic_data

    words, fixations = load_synthetic_data()
    still = api.plot_scanpath(
        words,
        fixations,
        background_color=background,
        saccade_color_mode="type",
        legend_layout={"saccades": {"position": "top-right-inside"}},
    )
    assert still.layout.legend3.bgcolor.startswith(panel)
    trials = api.list_trials(words, fixations)
    a, b = trials.iloc[0], trials.iloc[-1]
    replay = api.animate_scanpath(
        words,
        fixations,
        participant=a.iloc[0],
        trial=a.iloc[1],
        trial_b=(b.iloc[0], b.iloc[1]),
        background_color=background,
    )
    assert replay.layout.legend.bgcolor.startswith(panel)
    assert replay.layout.sliders[0].currentvalue.font.color == readout
