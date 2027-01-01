"""Streamlit AppTest integration: spin up the app and assert key surfaces render.

Companion file: ``tests/test_apptest_flows.py`` drives multi-step *flows*
through the same harness — overriding a column mapping and checking the
re-derived data, narrowing the trial pool with the condition/annotation filters
(incl. the empty-pool state), and building the bulk-export zip from the Export
subtab. Add render-level checks here; add "change a control, assert the next
render" checks there.
"""

from __future__ import annotations

import json
import re
from unittest import mock

import pandas as pd
import pytest

from scanpath_studio.dataio.data import read_sample_raw_gaze
from scanpath_studio.shared.constants import (
    DATASET_NAME_MAX_CHARS,
    DEMO_CHOICE,
    ONESTOP_REGIME_CHOICES,
    POTEC_CHOICE,
)
from scanpath_studio.shared.icons import ICONS
from scanpath_studio.shared.session_keys import CorpusSection
from scanpath_studio.ui import controls, dialogs, trial_filters_ui, uploads
from scanpath_studio.ui import menu as menu_mod
from scanpath_studio.ui.wizard import _SCREEN_KNOW, _SETUP_MODE_KEYS
from tests import made_up_study
from tests.conftest import (
    APP_SCRIPT,
    SUBTAB_COMPARISONS,
    SUBTAB_EXPORT,
    SUBTAB_KEY,
    SUBTAB_LINE_ASSIGNMENT,
    SUBTAB_SHARE,
    answer_setup_step,
    armed_dialog,
    editor_key,
    editor_owners,
    empty_corpus_folders,
    open_data_view,
    open_dataset_editor,
    picked_trial_id,
    pin_data_view,
    pin_view,
    rendered_keys,
)

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


SYNTHETIC_SOURCE = "Synthetic test trial"


def edit_row_key(token: str) -> str:
    """The ✏️ Edit button on ``token``'s row of 📂 Available datasets."""
    from scanpath_studio.ui.app import _dataset_row_slug

    return f"dataset_row_edit_{_dataset_row_slug(token)}"


def _make_apptest(*, synthetic: bool = False) -> AppTest:
    """Build an AppTest for the app.

    Booting the bundled demo renders every tab over a large dataset (~5s).
    ``synthetic=True`` pre-seeds the "Synthetic test trial" source *before* the
    first ``run()``, so the app boots straight into the tiny synthetic trial
    (6 words / 9 fixations) — the same surfaces render ~10x faster and there's
    no throwaway demo render. Use it for tests that don't assert on the demo's
    specific richness; a few launch/multi-trial tests stay on the demo as the
    real-default-experience guardrails.
    """
    at = AppTest.from_file(APP_SCRIPT)
    if synthetic:
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
    return at


def _replay_tour(at: AppTest) -> None:
    """Open Task guides and start the sample from its action."""
    at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.TaskGuides()
    at.run(timeout=30)
    at.button(key="tutorial_start_welcome").click().run(timeout=30)


def _enter_add_data(at: AppTest) -> None:
    """Click the Add-dataset button, wherever the app currently keeps it.

    It lives on the Data page, the only way in — so reaching it means
    switching views first.
    """
    open_data_view(at)
    add = [b for b in at.button if b.key == "add_data_btn"]
    assert add, "Add data button not rendered on the Data page"
    add[0].click()


@pytest.mark.timeout(60)
class TestAppLaunches:
    def test_app_launches_with_bundled_demo(self):
        # The bundled demo must boot the full five-tab UI cleanly: no Python
        # exceptions and no st.error surfaced on the default render.
        at = _make_apptest()
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"

    def test_wordmark_ships_and_does_not_double_up_in_the_page(self):
        """The name is the header wordmark, and *only* that.

        Two things worth failing on. The image must **exist inside the
        package** — it is declared in `pyproject.toml`'s `package-data`, and a
        logo that slipped back outside it would leave every pip install with an
        empty header while a source checkout looked fine. And the page body must
        not print the title or its one-line description, or the app says its
        own name twice, a row apart.

        `st.logo` writes into Streamlit's header strip, which `AppTest` does not
        expose (it has no `.logo`), so the element itself is browser-verified.
        """
        from scanpath_studio.ui import app as app_mod

        assert app_mod.LOGO_PATH.is_file(), (
            f"the wordmark must live inside the package (looked in "
            f"{app_mod.LOGO_PATH}); see pyproject.toml package-data"
        )

        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert not [t for t in at.title if "Scanpath Studio" in t.value], (
            "the title is the header wordmark now; printing it again duplicates it"
        )
        assert not [
            c for c in at.caption if "Interactive visualization of eye" in c.value
        ], "the one-line description lives in About, not in the page chrome"

    def test_nothing_renders_into_the_sidebar(self):
        """Nothing is written to the sidebar.

        Streamlit only draws sidebar chrome when something is written there, so
        one stray ``st.sidebar.*`` call anywhere in the render path draws a
        sidebar panel, half-populated. Assert the container is empty rather
        than trusting a grep: the call could be behind any branch.
        """
        at = _make_apptest()
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        stray = [
            name
            for name in ("button", "selectbox", "toggle", "expander", "markdown")
            if len(getattr(at.sidebar, name))
        ]
        assert not stray, f"these still render into the sidebar: {stray}"

    def test_a_panel_cannot_default_back_into_the_sidebar(self):
        """``render_trial_filters`` has no default host: falling back to
        ``st.sidebar`` would draw the whole filter panel into chrome the app
        never renders. The host is required, so forgetting it is a TypeError
        rather than a panel nobody can see."""
        with pytest.raises(TypeError, match="host"):
            trial_filters_ui.render_trial_filters(pd.DataFrame(), pd.DataFrame())

    def test_the_session_entry_is_gone(self):
        """💾 Session is not in the nav, and no popover stands in for it.

        Its blocks live where each is used — Debug in ❓ Help, the recovery
        status on the Data page, the settings file in Share → File.
        """
        from scanpath_studio.ui import menu

        assert not hasattr(menu, "_ACTION_PAGES")
        at = _make_apptest()
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        labels = {p.proto.popover.label for p in at.get("popover")}
        for gone in ("💾 Session", "❓ Help", "💾 Save & restore", "🗄️ Recovery cache"):
            assert gone not in labels, labels

    def test_debug_mode_survives_the_dialog_closing(self):
        """The 🐛 Debug gate is not the toggle's own widget key.

        A dialog body is a fragment: it runs only while the modal is open, and
        Streamlit drops a widget's key at the end of any run in which it did not
        render. With `key=DEBUG_STATE_KEY`, dismissing the modal would turn
        debug mode back off.
        """
        from scanpath_studio.ui.debug_log import DEBUG_STATE_KEY

        at = _make_apptest()
        at.session_state[DEBUG_STATE_KEY] = True
        at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.Debug()
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # A run with the dialog closed must leave the durable gate alone.
        at.run(timeout=30)
        assert at.session_state[DEBUG_STATE_KEY] is True

    def test_configure_and_preprocessing_left_the_menu_bar(self):
        """The two setup groups are the Data page's, not the bar's.

        A trigger left on the bar would give one job two doors, which is the
        whole complaint the page exists to answer.
        """
        at = _make_apptest()
        at.run(timeout=30)
        labels = {p.proto.popover.label for p in at.get("popover")}
        assert "⚙️ Configure" not in labels
        assert "🧹 Preprocessing" not in labels

    def test_synthetic_data_source_renders(self):
        # The "Synthetic test trial" source should load + render without error.
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"

    def test_multiple_comparison_tab_renders(self):
        # Open the Comparisons subtab with a restored grid width. The bundled
        # demo has several readers of each paragraph, so matching the same text
        # yields real comparison scanpaths for the grid to draw.
        at = _make_apptest()
        at.session_state["multi_n_cols"] = 3
        at.session_state[SUBTAB_KEY] = SUBTAB_COMPARISONS
        at.run(timeout=120)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        # The Columns slider is the Comparisons panel's own, and keeps the
        # restored width rather than resetting to its default of 2.
        columns = [s for s in at.slider if s.key == editor_key(at, "multi_n_cols")]
        assert columns, "the Comparisons panel did not render"
        assert columns[0].value == 3
        # The grid of matches drew, with its count line, rather than the
        # "no other trial matches" note.
        assert "Matching trials" in " ".join(m.value for m in at.markdown)
        counts = [c.value for c in at.caption if re.search(r"\d+ match", c.value)]
        assert counts, "the match count line should render above the grid"

    def test_stimulus_image_with_manual_alignment_renders(self):
        # The bundled demo ships a per-trial stimulus image. Turning it on
        # and applying a manual origin nudge + scale (the "Align to text"
        # controls) must render without exceptions / errors.
        at = _make_apptest()
        at.session_state["global_show_stimulus_image"] = True
        at.session_state["global_stimulus_image_offset_x"] = 30.0
        at.session_state["global_stimulus_image_offset_y"] = -20.0
        at.session_state["global_stimulus_image_scale"] = 1.25
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"

    def test_animation_export_controls_render(self):
        # With Animate on, the Export subtab offers the HTML/GIF/MP4 selector.
        # Selecting a rasterized format must render its options + Render button
        # without crashing (and without triggering the expensive Kaleido render).
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        at.session_state["single_animate"] = True
        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT  # open it to load it
        at.run(timeout=30)
        assert any(
            list(widget.options) == ["HTML", "GIF", "MP4"]
            for widget in at.segmented_control
        )
        at.session_state["anim_export_format"] = "MP4"
        # Re-pin the subtab: the tab bar is itself a widget, so any *other*
        # programmatic change lets it fall back to its default and the panel
        # under test silently doesn't render — the assertions below would then
        # pass without ever reaching the rasterized branch.
        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        # The rasterized branch really rendered: its options and Render button.
        assert [s for s in at.select_slider if s.label == "Resolution"]
        assert [b for b in at.button if b.key == "anim_export_generate"]

    def test_single_trial_picker_degrades_without_slider(self):
        # There is one trial picker. With a single trial (synthetic source) it
        # must NOT instantiate a one-option
        # st.select_slider (that crashes the browser with `RangeError`); the
        # selectbox alone resolves it.
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        slider_keys = rendered_keys(at, at.select_slider)
        assert "single_trial_id" not in slider_keys, (
            "single-option select_slider rendered — this crashes the browser"
        )
        # The lone synthetic trial still resolves (its id surfaces in a picker /
        # the chips).
        markdown = " ".join(m.value for m in at.markdown)
        options = " ".join(
            str(list(w.options))
            for w in [*at.selectbox, *at.select_slider]
            if getattr(w, "options", None) is not None
        )
        assert "synthetic_2line_demo" in (markdown + " " + options)

    def test_multi_trial_picker_has_slider_and_arrows(self):
        # With several trials (bundled demo) the picker shows the scrubbing slider
        # plus ◀ ▶ step buttons.
        at = _make_apptest()
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert "single_trial_id" in rendered_keys(at, at.select_slider)
        btn_keys = {b.key for b in at.button if b.key}
        assert {"single_prev_trial", "single_next_trial"} <= btn_keys, (
            "trial ◀ ▶ step buttons missing"
        )
        # The keys a trial change's loading card listens on (the page's own
        # script, `trial_loading.js`, configured by `loading.trial_loading_config`).
        from scanpath_studio.ui import loading

        assert {"single_prev_trial", "single_next_trial"} <= set(
            loading.TRIAL_STEP_KEYS
        )
        assert "single_trial_id" in loading.TRIAL_PICKER_KEYS
        assert "single_trial_id" in rendered_keys(at, at.selectbox)
        assert loading.TRIAL_SLIDER_KEYS == ("single_trial_pos",)

    def test_new_viz_toggles_build_without_error(self):
        # Flip several plot options (color-by-line — the "line" option in the
        # color-by selector — the outside-the-text highlight, gray background)
        # and confirm those code paths build without error. These pre-set values
        # mimic a Save & restore: the widgets must honour them (no inline
        # value=/index= override — see _VIZ_WIDGET_DEFAULTS) rather than reset.
        at = _make_apptest(synthetic=True)
        at.session_state["global_color_by"] = "line"
        at.session_state["global_fixclass_oob_mode"] = "Highlight"
        at.session_state["global_highlight_style"] = "Mark border"
        at.session_state["global_bg_choice"] = "Gray"
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        # The class modes are selectboxes in the 🧹 Filter table.
        mode = at.selectbox(key=editor_key(at, "global_fixclass_oob_mode"))
        assert mode.value == "Highlight", (
            "restored fixation-classification value was overridden by an inline default"
        )

    def test_drift_correction_in_place_builds(self):
        # Picking a drift-correction algorithm snaps fixations to their
        # assigned line on the main plot. Pre-seed the picker (mimics a restore)
        # and confirm the corrected figure builds and the setting is collected.
        at = _make_apptest(synthetic=True)
        at.session_state["global_drift_correction"] = "Attach"
        at.session_state["global_drift_connectors"] = True
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        assert at.session_state["global_drift_correction"] == "Attach"

    def test_line_assignment_comparison_grid_builds(self):
        # The "📐 Line assignment" subtab builds its comparison grid (original +
        # every algorithm) once the toggle is on. The synthetic trial has two
        # text lines, so there is drift to correct and the grid builds fast.
        at = _make_apptest(synthetic=True)
        at.session_state["align_grid_show"] = True
        at.session_state[SUBTAB_KEY] = SUBTAB_LINE_ASSIGNMENT
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        # These controls sit past the grid toggle, so they exist only once the
        # panel opened and the grid body ran.
        assert [s for s in at.slider if s.key == "align_grid_ncols"]
        assert [c for c in at.checkbox if c.key == "align_grid_connectors"]
        assert not [i for i in at.info if "only one text line" in i.value]

    def test_single_fixation_opacity_builds_without_error(self):
        # A restored fixation opacity < 1.0 must survive and the figure build.
        at = _make_apptest(synthetic=True)
        at.session_state["global_fixation_opacity"] = 0.5
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        assert at.session_state["global_fixation_opacity"] == 0.5

    def test_single_fixation_index_window(self):
        # Narrow the main plot's fixation-index window and confirm the
        # slice path rebuilds the figure without exceptions (bundled demo trials
        # have enough fixations for the range slider to render).
        at = _make_apptest()
        at.session_state["single_fix_range"] = (2, 5)
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        lo, hi = at.session_state["single_fix_range"]
        assert 1 <= lo <= hi

    def test_single_fix_range_clamped_when_max_shrinks(self):
        # A persisted window far past the trial's fixation count must clamp on
        # boot rather than crash the range slider.
        at = _make_apptest()
        at.session_state["single_fix_range"] = (900, 1000)
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"

    def test_compare_styles_collected_from_popover_keys(self):
        # Per-scanpath comparison styling lives inside the Fixation/Saccade
        # popovers. With Compare on, controls.collect_compare_styles reads the
        # cmp{idx}_* widget keys and threads them into the comparison figure (it
        # runs whenever single_compare_toggle is truthy, even single-trial). The
        # seeded values must survive (no inline default reset) and build cleanly.
        at = _make_apptest(synthetic=True)
        at.session_state["single_compare_toggle"] = True
        at.session_state["cmp0_fixation_color"] = "#123456"
        at.session_state["cmp0_hollow_fixations"] = True
        at.session_state["cmp1_saccade_color"] = "#abcdef"
        at.session_state["cmp1_saccade_style"] = "Dashed"
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        # The per-scanpath keys render in the layer popovers and keep their value.
        assert at.session_state["cmp0_fixation_color"] == "#123456"
        assert at.session_state["cmp1_saccade_style"] == "Dashed"

    def test_animate_checkbox_renders_animation(self):
        # With Animate on, the playback-speed slider must appear without error.
        at = _make_apptest(synthetic=True)
        at.session_state["single_animate"] = True
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        assert editor_key(at, "single_playback_speed") in [
            s.key for s in at.select_slider
        ]

    def test_bulk_export_whole_dataset_option(self):
        # The bundle scope includes the current trial, the whole dataset, and
        # the active filtered subset.
        at = _make_apptest()  # bundled 2-reader demo
        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT  # open it to load it
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        scope_radios = [r for r in at.radio if r.label == "Trials to include"]
        assert scope_radios, "bulk-export scope radio missing"
        assert scope_radios[0].options[:3] == [
            "This trial",
            "All trials, ignoring filters",
            "All filtered trials",
        ], f"unexpected scope options: {scope_radios[0].options}"

        # Narrow to a single participant, pick "All" (whole dataset), build clean.
        sel = [
            m for m in at.multiselect if m.key == editor_key(at, "filter_participants")
        ]
        assert sel, "participant filter missing"
        sel[0].set_value([sel[0].options[0]])
        at.session_state["bulk_export_scope"] = "All"
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"

    def test_narrow_by_text_participant_multiselects_render(self):
        # The inline "Narrow by" multiselects (filter_text_id /
        # filter_participants) narrow the pool.
        at = _make_apptest()  # bundled 2-reader demo
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        ms_keys = {m.key for m in at.multiselect if m.key}
        assert editor_key(at, "filter_participants") in ms_keys, (
            "Narrow-by participant multiselect missing"
        )
        assert editor_key(at, "filter_text_id") in ms_keys, (
            "Narrow-by text multiselect missing"
        )

        def _trial_option_count(app):
            box = [
                s for s in app.selectbox if s.key == editor_key(app, "single_trial_id")
            ]
            return len(box[0].options) if box else 0

        total = _trial_option_count(at)
        assert total > 1, "expected several trials in the demo"

        # Narrowing by participant shrinks the trial pool feeding the picker.
        part = next(
            m for m in at.multiselect if m.key == editor_key(at, "filter_participants")
        )
        part.set_value([part.options[0]])
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        assert _trial_option_count(at) < total, (
            "participant narrowing didn't shrink pool"
        )

    def test_narrow_by_text_shrinks_pool(self):
        # Picking a single text in the "Narrow by →
        # Text" multiselect leaves only that text's trials in the picker.
        at = _make_apptest()  # bundled 2-reader demo
        at.run(timeout=30)
        text_ms = [
            m for m in at.multiselect if m.key == editor_key(at, "filter_text_id")
        ]
        assert text_ms, "Narrow-by text multiselect missing"
        trial_box = next(
            s for s in at.selectbox if s.key == editor_key(at, "single_trial_id")
        )
        total = len(trial_box.options)
        text_ms[0].set_value([text_ms[0].options[0]])
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        narrowed = len(
            next(
                s for s in at.selectbox if s.key == editor_key(at, "single_trial_id")
            ).options
        )
        assert 0 < narrowed < total, (
            f"text narrowing didn't shrink pool ({narrowed}/{total})"
        )


@pytest.mark.timeout(90)
class TestSingleReportDatasets:
    """The whole app pipeline (load → normalize → filter → all five tabs)
    must run when a dataset ships only one of the two reports."""

    def _run_with_demo_override(self, monkeypatch, make_frames):
        import pandas as pd

        from scanpath_studio.dataio import data
        from scanpath_studio.ui import data_source

        words_raw, fix_raw = data.load_sample_data()
        words_raw = words_raw[words_raw["participant_id"] == "l37_273"]
        fix_raw = fix_raw[fix_raw["participant_id"] == "l37_273"]
        override = make_frames(words_raw, fix_raw, pd.DataFrame())
        monkeypatch.setattr(data_source, "load_sample_data", lambda *a, **k: override)

        at = _make_apptest()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"

    def test_fixations_only_dataset(self, monkeypatch):
        self._run_with_demo_override(
            monkeypatch, lambda words, fix, empty: (empty, fix)
        )

    def test_words_only_dataset(self, monkeypatch):
        self._run_with_demo_override(
            monkeypatch, lambda words, fix, empty: (words, empty)
        )


class TestLazySubtabs:
    """A per-trial subtab's body runs only when that tab is open.

    ``st.tabs`` executes every tab's body on every run; only the display is
    client-side, which would make the expensive panels a fixed tax on every
    rail tweak. Keyed tabs expose ``tab.open``, so the bodies are gated on it —
    which is only correct if opening a tab really does load it, and if the
    closed ones really are skipped.
    """

    def test_closed_subtabs_do_not_run_their_bodies(self, monkeypatch):
        import scanpath_studio.ui.app
        from scanpath_studio.ui import comparisons_tab
        from scanpath_studio.ui import tabs as tabs_module

        ran: list[str] = []
        for module, name in (
            (comparisons_tab, "render_multiple_comparison_tab"),
            (comparisons_tab, "render_alignment_comparison_tab"),
            (scanpath_studio.ui.app, "render_data_tables"),
            (tabs_module, "_render_view_export"),
        ):
            real = getattr(module, name)

            def spy(*a, _n=name, _r=real, **k):
                ran.append(_n)
                return _r(*a, **k)

            monkeypatch.setattr(module, name, spy)

        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Annotations is the default tab, so none of the four should have run.
        assert ran == [], f"a closed subtab still rendered: {ran}"

    def test_opening_a_subtab_loads_it(self):
        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        assert not [r for r in at.radio if r.label == "Trials to include"]

        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert [r for r in at.radio if r.label == "Trials to include"], (
            "opening the Export subtab did not load its body"
        )


@pytest.mark.timeout(90)
class TestDataInspectionTab:
    """Inspect the selected dataset and edit its column mapping."""

    def test_overview_opens_the_requested_table(self):
        at = _make_apptest(synthetic=True)
        pin_data_view(at)
        at.run(timeout=60)
        assert not at.exception, at.exception
        assert "Synthetic test trial" in [h.value for h in at.subheader]
        assert {"Participants", "Trials", "Texts"} <= {m.label for m in at.metric}
        assert not any(w.key == "data_table_choice" for w in at.selectbox)
        assert not any(getattr(w, "key", None) == "dataset_table_grid" for w in at.main)

        at.button(key="data_inspect_words").click()
        pin_data_view(at)
        at.run(timeout=60)
        assert not at.exception, at.exception
        assert at.session_state["data_inspection_panel"] == "Tables"
        headings = [h.value for h in at.subheader]
        assert headings[-6:] == [
            "Fixations",
            "Words",
            "Raw gaze samples",
            "Participants",
            "Trials",
            "Texts",
        ]
        assert any("data_table_words" in str(item.proto) for item in at.get("iframe"))
        assert "Participants" not in [m.label for m in at.metric]

    def test_column_mapping_uses_the_setup_field_grid(self):
        at = _make_apptest(synthetic=True)
        pin_data_view(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        at.button(key="data_edit_current").click()
        pin_data_view(at)
        at.run(timeout=60)

        mapping_cells = [
            m.value for m in at.markdown if "sps-readonly-map-value" in (m.value or "")
        ]
        assert mapping_cells, "column-mapping field grid not rendered"
        assert any("participant_id" in cell for cell in mapping_cells)
        assert any("trial_id" in cell for cell in mapping_cells)

    def test_top_level_nav_views(self):
        # Top-level navigation is Streamlit's own top nav — `st.navigation(
        # position="top")` — not a radio. `main_nav` is the mirror every other
        # reader (the tour, persistence) consults.
        from scanpath_studio.shared.constants import VIEW_CORPUS, VIEW_SCANPATH

        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # No main_nav radio.
        assert not [r for r in at.radio if r.key == "main_nav"], (
            "top-level nav should not be a radio"
        )
        # The router lands on the default page, and `main_nav` mirrors it.
        assert at.session_state["main_nav"] == VIEW_SCANPATH

        # A view *requested* by writing `main_nav` (what `url_state.go_scanpath` and the
        # tour do from `on_click` callbacks, where `st.switch_page` is illegal)
        # is honoured: `render_nav` reconciles the router to it.
        at.session_state["main_nav"] = VIEW_CORPUS
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["main_nav"] == VIEW_CORPUS

    def test_nav_click_is_not_bounced_back_by_the_reconciler(self):
        """Clicking the nav must stick — it must not read as "go back".

        `render_nav` reconciles a programmatically-requested view (written to
        `main_nav` from a callback, where `st.switch_page` is illegal) against
        the router's selection. Comparing `main_nav` to the selection directly
        would make a user's click — which moves the router while `main_nav`
        still holds last run's view — look exactly like a request to return,
        and the nav would bounce straight back. The reconciler compares against
        what it last mirrored itself; this pins it.
        """
        from scanpath_studio.shared.constants import VIEW_CORPUS, VIEW_SCANPATH
        from scanpath_studio.ui.menu import _MIRROR_KEY, _NAV_PAGES, render_nav

        class _FakePage:
            def __init__(self, title):
                self.title = title

        state = {"main_nav": VIEW_SCANPATH, _MIRROR_KEY: VIEW_SCANPATH}
        switched: list[str] = []

        # Stand in for the router: the user just clicked "Corpus Analysis".
        clicked = _FakePage(_NAV_PAGES[VIEW_CORPUS][0])
        with (
            mock.patch.object(menu_mod.st, "session_state", state),
            mock.patch.object(
                menu_mod.st, "Page", lambda *a, **k: _FakePage(k["title"])
            ),
            mock.patch.object(menu_mod.st, "navigation", lambda *a, **k: clicked),
        ):
            with mock.patch.object(
                menu_mod, "switch_to_view", lambda view: switched.append(view)
            ):
                active = render_nav()

        assert active == VIEW_CORPUS, "the click must land on Corpus Analysis"
        assert switched == [], f"the click was bounced back to {switched}"
        assert state["main_nav"] == VIEW_CORPUS

    def test_nav_pages_cover_every_view(self):
        """The nav offers every top-level entry, in order.

        `_NAV_PAGES` is what `switch_to_view` navigates through, so a missing entry
        is a view nothing can reach programmatically. 🗂️ Data comes **last**:
        setup comes first in time, but the two analysis views are where the
        work happens.

        ❓ Help is not here: it is a collapsible nav *section* of dialog-openers
        (`_HELP_PAGES`), which are actions rather than views — nothing
        navigates to one and stays.
        """
        from scanpath_studio.shared.constants import (
            VIEW_CORPUS,
            VIEW_DATA,
            VIEW_SCANPATH,
        )
        from scanpath_studio.ui.menu import _HELP_PAGES, _NAV_PAGES

        assert list(_NAV_PAGES) == [
            VIEW_SCANPATH,
            VIEW_CORPUS,
            VIEW_DATA,
        ]
        assert list(_HELP_PAGES) == [
            "help_tutorials",
            "help_faq",
            "help_shortcuts",
            "help_about",
            "help_feedback",
        ]


@pytest.mark.timeout(120)
class TestLeavingTheWizard:
    """Navigating away mid-wizard must not switch the app onto the half-built
    dataset."""

    def _in_wizard(self):
        """An app with the add-dataset wizard open and rendering.

        `main_nav` is deliberately not asserted: it mirrors Streamlit's own
        router, and AppTest's router does not follow the `st.switch_page` that
        `menu.render_nav` issues, so it reports the default page here whatever
        the app asked for. What matters — and what is checked — is that the
        wizard is open and its widgets are on screen.
        """
        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        _enter_add_data(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["_show_upload_wizard"] is True
        assert "cancel_add_data" in {b.key for b in at.button}
        return at

    def test_navigating_away_holds_the_page_and_asks(self):
        """The wizard keeps rendering and asks, instead of the app switching onto
        the unfinished upload and reporting "no data" over a session that still
        holds every finished dataset.

        Nothing here navigates — see the note in `app.main`: every way to move
        the router ends in `st.switch_page`, which aborts the run it is called
        in, and an aborted run renders no wizard, so `st.file_uploader` (the one
        widget `persist_state` cannot save) would lose its files before the
        question could be asked. The nav highlight is therefore allowed to sit on
        the view the user clicked while the page under it asks."""
        from scanpath_studio.shared.constants import VIEW_SCANPATH

        at = self._in_wizard()
        at.session_state["main_nav"] = VIEW_SCANPATH
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert armed_dialog(at) == dialogs.LeaveSetup(VIEW_SCANPATH)
        assert at.session_state["_show_upload_wizard"] is True
        keys = {b.key for b in at.button}
        assert {"wizard_leave_stay", "wizard_leave_discard"} <= keys
        # The wizard is still on screen — its own bar, not a "nothing to plot".
        assert "cancel_add_data" in keys
        # Nothing was uploaded, so the prompt does not speak of uploaded files.
        prompt = [w.value for w in at.warning if "Leave setup" in w.value]
        assert prompt and "what you filled in" in prompt[0]

    def test_keep_setting_up_dismisses_the_prompt(self):
        """…and *stays* dismissed. Nothing navigated, so the nav is still on the
        view the user declined; clearing the prompt without recording which view
        that was would re-ask it on every rerun.

        The click-processing run is deliberately *not* re-pinned. `render_nav`'s reconciliation (which `pin_view` drives by
        clearing its mirror) calls `st.switch_page` when it fires — a real
        rerun, early in the script, well before the dialog's own button is
        reached — and a button's "just clicked" value is one-shot: valid only
        for the script execution immediately following the actual click, not
        for one a same-run `st.rerun()` restarts from scratch. Pinning the
        same run as the click would silently drop it before the return value
        ever reads `True` — a race that can't happen in a real browser, since
        clicking a dialog button never asks the router to switch pages, but
        can here, since `pin_view` is a test-only stand-in for the router
        remembering its page. Left unpinned, the run resolves whichever page
        AppTest's router lands on, and that is what `WIZARD_STAY_KEY` records;
        so an unpinned rerun (the same page) must not re-ask, while pinning to
        a genuinely different view must."""
        at = self._in_wizard()
        pin_view(at, "Corpus Analysis")
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_leave_stay").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert not isinstance(armed_dialog(at), dialogs.LeaveSetup)
        assert at.session_state["_show_upload_wizard"] is True
        at.run(timeout=60)
        assert not [b for b in at.button if b.key == "wizard_leave_stay"]
        # A *different* view is a new question. Which view the stay recorded
        # depends on whether AppTest remembers the page a run finished on
        # (Corpus Analysis) or not (Scanpath), so ask from the other of the two.
        from scanpath_studio.shared.constants import WIZARD_STAY_KEY

        stayed = at.session_state[WIZARD_STAY_KEY]
        other = "Scanpath" if "Corpus" in str(stayed) else "Corpus Analysis"
        pin_view(at, other)
        at.run(timeout=60)
        assert [b for b in at.button if b.key == "wizard_leave_stay"]

    def test_discard_closes_the_wizard_and_restores_the_source(self):
        """Discarding leaves the wizard and puts the previous dataset back.

        The *destination* half — that the nav then completes the trip the user
        started — is browser-verified only: the callback requests it by writing
        `main_nav` (an `on_click` may not call `st.switch_page`), and AppTest's
        router does not follow the `switch_page` the reconciler then issues, so
        it reports the default page instead. What is asserted here is everything
        that lives in session state, including the part that matters most: the
        app must not be left pointing at the half-built upload."""
        at = self._in_wizard()
        previous = at.session_state["_prev_source"]
        pin_view(at, "Corpus Analysis")
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_leave_discard").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["_show_upload_wizard"] is False
        assert not isinstance(armed_dialog(at), dialogs.LeaveSetup)
        # Back on the dataset the wizard was opened from, not the half-built one
        # — which would read as data loss.
        assert at.session_state["data_source_choice"] == previous

    def test_discarding_an_upload_leaves_the_demo_loadable(self):
        """A discarded upload's header is not offered to the next dataset.

        The wizard stashes each uploaded file's header under the same
        ``col_map_<table>_header`` key a built-in source's mapping reads its
        options from, so the demo must map against its own columns again,
        Screen ID included, and load."""
        at = _make_apptest()
        at.run(timeout=90)
        _enter_add_data(at)
        at.run(timeout=90)
        at.file_uploader(key="col_map_fix_upload").set_value(
            (
                "fixations.csv",
                b"participant_id,trial_id,CURRENT_FIX_X,CURRENT_FIX_Y,"
                b"CURRENT_FIX_DURATION\np1,t1,100,200,210\np1,t2,90,210,200\n",
                "text/csv",
            )
        ).run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        pin_view(at, "Corpus Analysis")
        at.run(timeout=90)
        assert any("files you uploaded" in w.value for w in at.warning), [
            w.value for w in at.warning
        ]
        at.button(key="wizard_leave_discard").click().run(timeout=90)
        open_data_view(at, timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["_show_upload_wizard"] is False
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        assert at.session_state["col_map_fix_screen_id"] is not None


@pytest.mark.timeout(120)
class TestDatasetTable:
    """The 🗂️ Data page lists datasets as a table, with the per-row
    actions in the row they belong to."""

    NAME = "My corpus"

    def _at(self):
        import pandas as pd

        from scanpath_studio import api
        from scanpath_studio.dataio.data import load_sample_data

        words, fixations = api.load_scanpath_data(
            *load_sample_data(), names="canonical"
        )
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["_datasets"] = {
            self.NAME: {
                "words": words,
                "fixations": fixations,
                "raw_gaze": pd.DataFrame(),
                "filter_fields": [],
                "composite_trial_columns": [],
            }
        }
        at.session_state["data_source_choice"] = self.NAME
        pin_data_view(at, section="Dataset library")
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        return at

    @staticmethod
    def _table(at):
        """The table's rows, by value — `app.DATASET_TABLE_ROWS_KEY`'s records."""
        import pandas as pd

        from scanpath_studio.ui.app import DATASET_TABLE_ROWS_KEY

        records = at.session_state[DATASET_TABLE_ROWS_KEY]
        assert records, "dataset table not rendered on the Data page"
        return pd.DataFrame(records)

    @staticmethod
    def _click(at, key):
        """Click a table button and run, on the Data page (see `pin_view`)."""
        at.button(key=key).click()
        pin_data_view(at)
        at.run(timeout=90)

    @staticmethod
    def _slug(token):
        from scanpath_studio.ui.app import _dataset_row_slug

        return _dataset_row_slug(token)

    @staticmethod
    def _edit(token):
        return edit_row_key(token)

    def test_editing_a_library_row_opens_a_focused_editor(self):
        from scanpath_studio.shared.constants import (
            DATA_EDITOR_KEY,
            DATASET_EDITOR_OPEN_KEY,
        )

        at = self._at()
        self._click(at, self._edit(self.NAME))
        assert not at.exception, at.exception
        assert at.session_state[DATASET_EDITOR_OPEN_KEY]
        assert at.session_state["data_workspace"] == "Current dataset"
        assert at.main.get_by_key(DATA_EDITOR_KEY) is not None
        assert not any(getattr(w, "key", None) == "data_identity" for w in at.main)

    def test_opening_another_row_closes_an_untouched_editor(self):
        from scanpath_studio.shared.constants import (
            DATASET_EDITOR_OPEN_KEY,
            DEMO_CHOICE,
        )

        at = self._at()
        self._click(at, self._edit(self.NAME))
        pin_data_view(at, section="Dataset library")
        at.run(timeout=90)
        self._click(at, f"dataset_open_{self._slug(DEMO_CHOICE)}")
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The editor edits the open dataset, so opening another one closes it.
        assert DATASET_EDITOR_OPEN_KEY not in at.session_state
        assert at.session_state["data_source_choice"] == DEMO_CHOICE

    def test_the_table_lists_datasets_with_counts_and_row_actions(self):
        at = self._at()
        frame = self._table(at)
        row = frame[frame["Dataset"] == self.NAME]
        assert not row.empty, f"{self.NAME} missing from {list(frame['Dataset'])}"
        # Counts come from the frames already in memory, not from a reload.
        assert int(row["Participants"].iloc[0]) > 0
        assert int(row["Fixations"].iloc[0]) > 0
        assert row["Kind"].iloc[0] == "Private"
        assert set(frame["Kind"]) <= {"Sample", "Hand-drawn", "Private", "Public", ""}
        # Every row carries the row-wide button that opens it, keyed by its
        # dataset, and a dataset you added carries Remove too — the demo and
        # the public corpora have none, since removing one would only hide it
        # for the session with no way back. No row has a Details or rename
        # button.
        keys = {b.key for b in at.button}
        for token in frame["_token"]:
            slug = self._slug(token)
            assert f"dataset_open_{slug}" in keys, f"open missing for {token}"
            removable = f"dataset_row_remove_{slug}" in keys
            assert removable == (token == self.NAME), token
            # Every row can be edited, from the row itself.
            assert f"dataset_row_edit_{slug}" in keys, f"edit missing for {token}"
            for gone in ("dataset_details_", "dataset_row_rename_"):
                assert f"{gone}{slug}" not in keys
        assert not [k for k in keys if "rename" in str(k)]
        assert "dataset_edit_btn" not in keys
        # Status says whether a dataset can be opened — a stored
        # upload is in memory, so it opens at once.
        status = frame.set_index("_token")["Status"]
        assert status[self.NAME] == "Loaded"
        assert set(status) <= {
            "Loaded",
            "Available",
            "Not downloaded",
            "Opens in the desktop app",
            "Needs setup",
        }
        assert frame.set_index("_token")["Counts"][self.NAME] == "Loaded"
        demo = frame[frame["Dataset"].str.contains("demo", case=False)]
        if not demo.empty:
            # The demo is a OneStop subset, so it knows its language — on the
            # record, for the Language filter.
            assert demo["Language"].iloc[0]
        # Both ways to make a dataset are in the + Add dataset menu, and the
        # way to a public one.
        assert "create_manual_scanpath_btn" in keys
        assert "add_data_btn" in keys
        assert "data_open_public_dataset_btn" in keys
        # Marked Beta, with as many corpora as the library has rows.
        from scanpath_studio.ui.dataset_registry import public_catalogue

        corpora = f"{len(public_catalogue())} corpora so far"
        assert any(corpora in caption.value for caption in at.caption)

    def test_no_cell_ever_reads_none_or_nan(self):
        from scanpath_studio.ui.app import DATASET_TABLE_ROWS_KEY

        at = self._at()
        for record in at.session_state[DATASET_TABLE_ROWS_KEY]:
            for field, cell in record["_cells"].items():
                assert cell and cell not in {"None", "nan", "NaN", "<NA>"}, (
                    record["Dataset"],
                    field,
                    cell,
                )
                if record[field] is None:
                    assert cell != "0", "a missing count must not read as zero"

    def test_clicking_a_name_opens_it_and_moves_current_without_reordering(self):
        at = self._at()
        before = self._table(at)
        order = list(before["_token"])
        other = next(t for t in order if t != self.NAME)
        self._click(at, f"dataset_open_{self._slug(other)}")
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["data_source_choice"] == other
        after = self._table(at)
        assert list(after["_token"]) == order
        assert after.set_index("_token").loc[other, "_active"]
        assert not after.set_index("_token").loc[self.NAME, "_active"]

    def test_a_corpus_this_server_cannot_fetch_says_so_instead_of_opening(
        self, monkeypatch
    ):
        """On the hosted demo, clicking a public corpus that isn't on the server
        leaves the open dataset alone and says where the corpus does open,
        rather than opening the bundled demo in its place."""
        from scanpath_studio.dataio import potec

        monkeypatch.setattr(potec, "potec_present", lambda root: False)
        monkeypatch.setenv("SCANPATH_LOCAL_FS", "0")
        at = self._at()
        self._click(at, f"dataset_open_{self._slug(self.POTEC)}")
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["data_source_choice"] == self.NAME
        assert armed_dialog(at) == dialogs.UnreachableDataset(self.POTEC)
        assert any("desktop app" in str(m.value) for m in at.markdown)

    def test_a_local_install_still_opens_a_corpus_it_can_download(self, monkeypatch):
        from scanpath_studio.dataio import potec

        monkeypatch.setattr(potec, "potec_present", lambda root: False)
        at = self._at()
        self._click(at, f"dataset_open_{self._slug(self.POTEC)}")
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["data_source_choice"] == self.POTEC
        assert armed_dialog(at) is None

    def test_a_public_dataset_is_cited_beside_its_name(self):
        """A dataset of a public corpus names its paper; one you added
        doesn't."""
        at = self._at()
        cells = [m.value for m in at.markdown if "sps-ds-name" in str(m.value)]
        cited = {
            name: cite.group(1)
            if (cite := re.search(r"sps-ds-cite.>\((.*?)\)", c))
            else ""
            for c in cells
            for name in (re.search(r">([^<]*)<", c).group(1).strip(),)
        }
        assert cited["Sample data"] == "Berzak et al., 2025"
        assert cited["OneStop"] == "Berzak et al., 2025"
        assert cited["PoTeC"] == "Jakobi et al., 2025"
        assert cited[self.NAME] == ""

    def test_a_sorted_table_opens_the_row_that_was_clicked(self):
        """The row controls are keyed by dataset, so a sort cannot shift them."""
        from scanpath_studio.ui.app import _DATASET_TABLE_SORT_KEY

        at = self._at()
        self._click(at, "dataset_sort_participants")
        assert at.session_state[_DATASET_TABLE_SORT_KEY] == ("Participants", True)
        frame = self._table(at)
        # The last row that opens without reading a corpus off disk: a public
        # one whose files happen to be on this machine would load for minutes.
        target = frame.loc[frame["Kind"] != "Public", "_token"].iloc[-1]
        self._click(at, f"dataset_open_{self._slug(target)}")
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["data_source_choice"] == target

    def test_the_remove_confirmation_counts_the_annotations_it_takes(self):
        """It counts the annotations that leave with the upload, rather than
        promising they leave whatever the count."""
        from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY

        at = self._at()
        rows = at.session_state["_datasets"][self.NAME]["fixations"]
        trial_col = "unique_trial_id" if "unique_trial_id" in rows else "trial_id"
        pid, tid = (
            str(v) for v in rows[["participant_id", trial_col]].iloc[0].tolist()
        )
        at.session_state[ANNOTATIONS_STATE_KEY] = {
            (pid, tid): {"star": True, "tags": [], "note": ""}
        }
        at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.RemoveDataset(self.NAME)
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        asks = [w.value for w in at.warning if "Remove" in str(w.value)]
        assert asks and "its 1 annotation are deleted" in asks[0]

    def test_an_uploads_new_name_is_applied_by_save_changes(self):
        """Renaming is the editor's **Name** field. An upload's editor
        widgets are keyed by its name, so the rename waits for ✅ Save changes —
        and until then it is an unsaved change, which ✕ Cancel asks about."""
        from scanpath_studio.ui.dataset_editor import (
            EDITOR_NAME_FIELD_KEY,
        )

        at = self._at()
        self._click(at, self._edit(self.NAME))
        field = next(
            t for t in at.text_input if t.key == editor_key(at, EDITOR_NAME_FIELD_KEY)
        )
        assert field.value == self.NAME
        field.input("Pilot study")
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert self.NAME in at.session_state["_datasets"]  # not yet
        assert at.session_state[EDITOR_NAME_FIELD_KEY] == "Pilot study"
        assert at.session_state["_remap_dirty"] is True
        # ✅ Save changes applying it is `tests/test_remap.py`'s — this
        # fixture's upload has no saved mapping for Save to validate.

    def test_a_built_in_datasets_name_is_an_alias_set_by_save(self):
        """Its name and description wait for ✅ Save changes like the rest of
        the edit."""
        from scanpath_studio.shared.constants import (
            DATASET_DESCRIPTIONS_KEY,
            DEMO_CHOICE,
        )
        from scanpath_studio.ui.app import DATASET_ALIASES_KEY, _description_field_key
        from scanpath_studio.ui.dataset_editor import (
            EDITOR_NAME_FIELD_KEY,
        )

        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = DEMO_CHOICE
        pin_data_view(at)
        at.run(timeout=90)
        self._click(at, "data_edit_current")
        field = next(
            t for t in at.text_input if t.key == editor_key(at, EDITOR_NAME_FIELD_KEY)
        )
        field.input("Demo, renamed")
        text = next(
            t
            for t in at.text_area
            if t.key == editor_key(at, _description_field_key(DEMO_CHOICE))
        )
        text.input("My own words.")
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Not yet — and an unsaved change.
        for key in (DATASET_ALIASES_KEY, DATASET_DESCRIPTIONS_KEY):
            assert key not in at.session_state or DEMO_CHOICE not in (
                at.session_state[key] or {}
            )
        self._click(at, "builtin_mapping_save")
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state[DATASET_ALIASES_KEY][DEMO_CHOICE] == "Demo, renamed"
        assert at.session_state[DATASET_DESCRIPTIONS_KEY][DEMO_CHOICE] == (
            "My own words."
        )
        # The source's token — its load path and share-link identity — stays.
        assert at.session_state["data_source_choice"] == DEMO_CHOICE

    def test_remove_arms_the_confirmation_for_its_own_row(self):
        at = self._at()
        self._click(at, "dataset_sort_dataset")
        self._click(at, f"dataset_row_remove_{self._slug(self.NAME)}")
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Armed, not removed: a confirmation stands between the two.
        assert armed_dialog(at) == dialogs.RemoveDataset(self.NAME)
        assert self.NAME in at.session_state["_datasets"]

    def test_edit_on_its_row_opens_the_editor(self):
        from scanpath_studio.ui.app import DATASET_EDITOR_OPEN_KEY

        at = self._at()
        self._click(at, self._edit(self.NAME))
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state[DATASET_EDITOR_OPEN_KEY] is True
        assert at.session_state["data_source_choice"] == self.NAME
        # The description is edited on this screen.
        from scanpath_studio.ui.app import _description_field_key

        assert [
            t
            for t in at.text_area
            if t.key == editor_key(at, _description_field_key(self.NAME))
        ]

    def test_edit_on_another_row_opens_that_dataset_and_its_editor(self):
        from scanpath_studio.ui.app import DATASET_EDITOR_OPEN_KEY, FOCUS_MAPPING_KEY

        at = self._at()
        self._click(at, self._edit(DEMO_CHOICE))
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["data_source_choice"] == DEMO_CHOICE
        assert at.session_state[DATASET_EDITOR_OPEN_KEY] is True
        assert at.session_state[FOCUS_MAPPING_KEY] == DEMO_CHOICE

    def test_edit_on_another_row_asks_before_leaving_an_unsaved_edit(self):
        """The open editor's *Leave without saving?* comes first; ✕ Leave then
        opens the other dataset with its editor raised."""
        from scanpath_studio.ui import app as app_mod
        from scanpath_studio.ui.app import DATASET_EDITOR_OPEN_KEY, FOCUS_MAPPING_KEY
        from scanpath_studio.ui.dataset_editor import (
            EDITOR_NAME_FIELD_KEY,
        )

        at = self._at()
        self._click(at, self._edit(self.NAME))
        next(
            t for t in at.text_input if t.key == editor_key(at, EDITOR_NAME_FIELD_KEY)
        ).input("Pilot study")
        pin_data_view(at)
        at.run(timeout=90)
        pin_data_view(at, section="Dataset library")
        at.run(timeout=90)
        self._click(at, self._edit(DEMO_CHOICE))
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        leave = dialogs.LeaveEditor(target=DEMO_CHOICE, edit=True)
        assert armed_dialog(at) == leave
        assert at.session_state["data_source_choice"] == self.NAME
        # ✕ Leave itself — AppTest cannot click inside this page's dialogs
        # (cf. `test_delete_is_wired_to_the_remover`), so its action runs directly.
        state = {
            dialogs.OPEN_DIALOG_KEY: leave,
            DATASET_EDITOR_OPEN_KEY: True,
            FOCUS_MAPPING_KEY: self.NAME,
        }
        with mock.patch.object(app_mod.st, "session_state", state):
            app_mod._leave_dataset_editor(leave)
        assert state["_pending_source_choice"] == DEMO_CHOICE
        assert state[DATASET_EDITOR_OPEN_KEY] is True
        assert state[FOCUS_MAPPING_KEY] == DEMO_CHOICE
        assert dialogs.OPEN_DIALOG_KEY not in state

    def test_a_description_written_on_the_editor_waits_for_save(self):
        """Typed on ✏️ Edit dataset, it is an unsaved change until ✅ Save
        changes, which stores it in the descriptions
        dict the recovery cache persists — not on the upload's entry, whose
        every non-frame field is part of the cache's dataset identity."""
        from scanpath_studio.shared.constants import DATASET_DESCRIPTIONS_KEY
        from scanpath_studio.ui.app import _description_field_key

        at = self._at()
        self._click(at, self._edit(self.NAME))
        field = next(
            t
            for t in at.text_area
            if t.key == editor_key(at, _description_field_key(self.NAME))
        )
        field.input("Twelve readers, two texts. A pilot.")
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert DATASET_DESCRIPTIONS_KEY not in at.session_state or self.NAME not in (
            at.session_state[DATASET_DESCRIPTIONS_KEY] or {}
        )
        assert "description" not in at.session_state["_datasets"][self.NAME]

    def test_the_annotations_tab_flags_entries_on_trials_it_has_not_loaded(self):
        """The store is the dataset's own, so the tab lists all of it
        — an entry on a trial the dataset has not loaded is flagged in the
        *In dataset* column, not hidden (it would be out of reach otherwise)."""
        from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY

        at = self._at()
        rows = at.session_state["_datasets"][self.NAME]["fixations"]
        # The trial picker's id — the one an annotation is keyed by.
        trial_col = "unique_trial_id" if "unique_trial_id" in rows else "trial_id"
        pid, tid = (
            str(v) for v in rows[["participant_id", trial_col]].iloc[0].tolist()
        )
        at.session_state[ANNOTATIONS_STATE_KEY] = {
            (pid, tid): {"star": True, "tags": ["Review"], "note": "Mine."},
            ("nobody", "nothing"): {"star": True, "tags": [], "note": "Not here."},
        }
        at.session_state["data_inspection_panel"] = "Annotations"
        pin_data_view(at, section="Current dataset")
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        tables = [
            d.value
            for d in at.dataframe
            if "Note" in getattr(d.value, "columns", []) and "Star" in d.value.columns
        ]
        assert len(tables) == 1
        table = tables[0].set_index("Note")
        assert list(table.index) == ["Mine.", "Not here."]
        assert table["In dataset"].to_dict() == {"Mine.": True, "Not here.": False}
        assert any("hasn't loaded" in str(c.value) for c in at.caption)

    def test_library_search_works_on_short_and_long_lists(self):
        import pandas as pd

        from scanpath_studio import api
        from scanpath_studio.dataio.data import load_sample_data
        from scanpath_studio.ui.app import DATASET_SEARCH_KEY

        at = self._at()
        assert at.text_input(key=editor_key(at, DATASET_SEARCH_KEY))

        words, fixations = api.load_scanpath_data(
            *load_sample_data(), names="canonical"
        )
        entry = {
            "words": words,
            "fixations": fixations,
            "raw_gaze": pd.DataFrame(),
            "filter_fields": [],
            "composite_trial_columns": [],
        }
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["_datasets"] = {f"Study {i}": dict(entry) for i in range(9)}
        at.session_state["data_source_choice"] = "Study 0"
        # Seeded before the run rather than typed between runs: AppTest drops a
        # value set on a widget inside a fragment (the table is one) before the
        # next run reads it — the browser keeps it, as it does every widget's.
        at.session_state[DATASET_SEARCH_KEY] = "study 3"
        pin_data_view(at, section="Dataset library")
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert [t for t in at.text_input if t.key == editor_key(at, DATASET_SEARCH_KEY)]
        shown = {b.key for b in at.button if str(b.key).startswith("dataset_open_")}
        assert shown == {f"dataset_open_{self._slug('Study 3')}"}

    def test_a_corpus_the_demo_stands_in_for_keeps_its_published_counts(
        self, monkeypatch
    ):
        """PoTeC picked but not on disk: the loader shows the bundled demo in its
        place, and the table must not count those demo rows as PoTeC's
        *loaded* figures — or remember them. The row keeps its published
        figures, with *Not downloaded* as a state of its own."""
        from scanpath_studio.dataio import potec

        monkeypatch.setattr(potec, "potec_present", lambda root: False)
        token = "PoTeC — Potsdam Textbook Corpus"
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = token
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        row = self._table(at).set_index("_token").loc[token]
        assert row["_active"]
        assert row["Counts"] == "Published"
        assert row["Status"] == "Not downloaded"
        assert row["Participants"] == 75

    def _status_with(self, monkeypatch, *, opened: str, present: bool) -> str:
        from scanpath_studio.dataio import potec

        monkeypatch.setattr(potec, "potec_present", lambda root: present)
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = opened
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        return self._table(at).set_index("_token").loc[self.POTEC, "Status"]

    POTEC = "PoTeC — Potsdam Textbook Corpus"

    def test_a_missing_corpus_says_so_whether_or_not_it_is_open(self, monkeypatch):
        """Status says whether the corpus' files are there, not where its
        remembered counts came from — the same way whichever dataset is open."""
        from scanpath_studio.shared.constants import DEMO_CHOICE

        closed = self._status_with(monkeypatch, opened=DEMO_CHOICE, present=False)
        opened = self._status_with(monkeypatch, opened=self.POTEC, present=False)
        assert closed == opened == "Not downloaded"

    def test_a_corpus_whose_files_are_here_is_available_before_it_is_opened(
        self, monkeypatch
    ):
        from scanpath_studio.shared.constants import DEMO_CHOICE

        assert self._status_with(monkeypatch, opened=DEMO_CHOICE, present=True) == (
            "Available"
        )

    def test_the_open_dataset_says_one_sentence_and_its_home_page(self):
        """An unavailable PoTeC keeps its home page and identifies the demo recordings on display."""
        from scanpath_studio.dataio import potec

        token = "PoTeC — Potsdam Textbook Corpus"
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = token
        pin_data_view(at)
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(potec, "potec_present", lambda root: False)
            at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        captions = [str(c.value) for c in at.caption]
        assert any(
            "[Home page ↗](https://github.com/DiLi-Lab/PoTeC)" in c for c in captions
        )
        assert any("original recordings for every screen" in c for c in captions)
        assert all("Fixation positions are reconstructed" not in c for c in captions)
        assert any("belong to the sample data" in msg.value for msg in at.info)
        # What an *About this dataset* popover would write (its own label is
        # not in the tree).
        tree = str(at._tree)
        assert "Published figures" not in tree
        assert "Where the coordinates come from" not in tree


@pytest.mark.timeout(90)
class TestDatasetRename:
    """A dataset the user added can be renamed after the fact.

    Reads, annotations and settings are owned by a stable dataset key.

    The rename lives in exactly **one** place: the **Name** field on
    ✏️ Edit dataset.
    """

    NAME = "My corpus"

    @pytest.fixture(autouse=True)
    def _session(self):
        """A clean ``st.session_state`` per test.

        Bare mode (no ``streamlit run``) gives a real, writable session state
        that persists for the process, so it has to be cleared between tests.
        """
        import streamlit as st

        st.session_state.clear()
        yield st.session_state
        st.session_state.clear()

    def _store(self, _session, *names):
        _session["_datasets"] = {name: {"words": name} for name in names}
        _session["data_source_choice"] = names[0]

    def test_rename_keeps_the_store_and_selection(self, _session):
        from scanpath_studio.ui import wizard

        self._store(_session, self.NAME)
        assert wizard.rename_dataset(self.NAME, "Reading study 2026") == (
            "Reading study 2026"
        )

        assert set(_session["_datasets"]) == {self.NAME}
        assert _session["data_source_choice"] == self.NAME
        assert wizard.app.dataset_display_name(self.NAME) == "Reading study 2026"

    def test_a_taken_name_is_suffixed(self, _session):
        from scanpath_studio.ui import wizard

        self._store(_session, self.NAME, "Other corpus")
        assert wizard.rename_dataset(self.NAME, "Other corpus") == "Other corpus (2)"

        assert wizard.app.dataset_display_name(self.NAME) == "Other corpus (2)"
        # Both datasets survive — a rename must never overwrite another entry's
        # frames, which is what an un-suffixed re-key would do.
        assert _session["_datasets"]["Other corpus"] == {"words": "Other corpus"}

    def test_the_compare_dataset_follows_the_rename(self, _session):
        """Compare's scanpath B names its corpus by the same string."""
        from scanpath_studio.shared.session_keys import COMPARE_SOURCE_STATE_KEY
        from scanpath_studio.ui import wizard

        self._store(_session, self.NAME)
        _session[COMPARE_SOURCE_STATE_KEY] = self.NAME
        wizard.rename_dataset(self.NAME, "Renamed corpus")

        assert _session[COMPARE_SOURCE_STATE_KEY] == self.NAME

    def test_the_description_follows_the_rename_and_leaves_with_the_dataset(
        self, _session
    ):
        from scanpath_studio.dataio import persistence
        from scanpath_studio.shared.constants import DATASET_DESCRIPTIONS_KEY
        from scanpath_studio.ui import wizard

        self._store(_session, self.NAME)
        _session[DATASET_DESCRIPTIONS_KEY] = {self.NAME: "A pilot."}
        wizard.rename_dataset(self.NAME, "Pilot")
        assert _session[DATASET_DESCRIPTIONS_KEY] == {self.NAME: "A pilot."}
        wizard.remove_session_dataset(self.NAME)
        assert _session[DATASET_DESCRIPTIONS_KEY] == {}
        # Persisted as a session key, so it survives a restart without making
        # the recovery cache rewrite any stored frames.
        assert DATASET_DESCRIPTIONS_KEY in persistence._SESSION_KEYS

    def test_removing_an_upload_takes_its_annotations(self, _session):
        """The confirmation says the annotations leave with the upload, and
        they do: all of its own go — and none of another dataset's, even on a
        trial with the same ids."""
        import scanpath_studio.dataio.annotations as annotations_mod
        from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY
        from scanpath_studio.ui import wizard

        self._store(_session, self.NAME, "Other")
        note = {"star": False, "tags": [], "note": "n"}
        annotations_mod.activate_dataset(_session, self.NAME)
        _session[ANNOTATIONS_STATE_KEY].update(
            {("p1", "t1"): dict(note), ("p1", "t1", "s2"): dict(note)}
        )
        annotations_mod.activate_dataset(_session, "Other")
        _session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = dict(note)
        assert len(wizard.upload_annotations(self.NAME)) == 2
        wizard.remove_session_dataset(self.NAME)
        assert set(_session[ANNOTATIONS_STATE_KEY]) == {("p1", "t1")}
        assert annotations_mod.store_for(_session, self.NAME) == {}

        # Removing the *selected* upload empties the store it leaves behind.
        wizard.remove_session_dataset("Other")
        assert _session[ANNOTATIONS_STATE_KEY] == {}

    def test_a_renamed_upload_keeps_its_annotations(self, _session):
        """The store is keyed by the dataset's name, so it moves."""
        import scanpath_studio.dataio.annotations as annotations_mod
        from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY
        from scanpath_studio.ui import wizard

        self._store(_session, self.NAME, "Other")
        annotations_mod.activate_dataset(_session, self.NAME)
        _session[ANNOTATIONS_STATE_KEY][("p1", "t1")] = {
            "star": True,
            "tags": [],
            "note": "",
        }
        annotations_mod.activate_dataset(_session, "Other")
        assert wizard.rename_dataset(self.NAME, "Pilot") == "Pilot"
        assert set(annotations_mod.store_for(_session, self.NAME)) == {("p1", "t1")}
        assert annotations_mod.store_for(_session, "Pilot") == {}

    def test_a_built_in_source_label_cannot_be_shadowed(self, _session):
        """A stored dataset named exactly like a built-in source would put a
        duplicate option in the picker and hijack that source's load branch."""
        from scanpath_studio.shared.constants import DEMO_CHOICE
        from scanpath_studio.ui import wizard

        self._store(_session, self.NAME)
        wizard.rename_dataset(self.NAME, DEMO_CHOICE)

        assert DEMO_CHOICE not in _session["_datasets"]
        assert wizard.app.dataset_display_name(self.NAME) == f"{DEMO_CHOICE} (uploaded)"

    def test_every_built_in_source_label_is_reserved(self, _session):
        """Derived from the picker's own tokens and the corpus registry, not a
        hand list: a new built-in must not be nameable by an upload either."""
        from scanpath_studio.shared import constants
        from scanpath_studio.ui import app, dataset_registry, wizard

        choices = {
            value
            for name, value in vars(constants).items()
            if name.endswith("_CHOICE") and isinstance(value, str)
        }
        labels = choices | set(dataset_registry.public_dataset_registry())
        assert labels <= app.reserved_source_names()
        for label in sorted(labels):
            assert wizard.safe_dataset_name(label) != label, label

    def test_a_name_holding_another_datasets_annotations_is_taken(self, _session):
        """A stale store under a name must never be inherited."""
        import scanpath_studio.dataio.annotations as annotations_mod
        from scanpath_studio.ui import wizard

        _session[annotations_mod.DATASET_STORE_KEY] = {
            "Pilot": {("p1", "t1"): {"star": True, "tags": [], "note": ""}}
        }
        assert wizard.safe_dataset_name("Pilot") == "Pilot (2)"
        self._store(_session, self.NAME)
        assert wizard.rename_dataset(self.NAME, "Pilot") == "Pilot (2)"

    def test_the_demo_standing_in_for_a_corpus_keeps_the_demos_annotations(
        self, _session
    ):
        """When a corpus isn't on disk the demo is shown in its place,
        so a star made there is on the demo's trials and filed as the demo's."""
        import scanpath_studio.dataio.annotations as annotations_mod
        from scanpath_studio.ui import app, dataset_registry

        corpus = "Some corpus"
        annotations_mod.activate_dataset(_session, app.DEMO_CHOICE)
        _session[annotations_mod.ANNOTATIONS_STATE_KEY][("p1", "t1")] = {
            "star": True,
            "tags": [],
            "note": "",
        }
        # A run opening the missing corpus: activated by its name, then the
        # loader reports the stand-in.
        annotations_mod.activate_dataset(_session, app.annotations_owner(corpus))
        _session[dataset_registry.PLACEHOLDER_SHOWN_KEY] = True
        app._file_annotations_under_shown_dataset(corpus)
        assert _session[annotations_mod.OWNER_KEY] == app.DEMO_CHOICE
        assert set(_session[annotations_mod.ANNOTATIONS_STATE_KEY]) == {("p1", "t1")}
        # The next run goes straight to the demo — no swap and back.
        assert app.annotations_owner(corpus) == app.DEMO_CHOICE
        assert not annotations_mod.activate_dataset(
            _session, app.annotations_owner(corpus)
        )
        # Once the corpus is there, it gets its own (empty) store.
        _session[dataset_registry.PLACEHOLDER_SHOWN_KEY] = False
        app._file_annotations_under_shown_dataset(corpus)
        assert _session[annotations_mod.OWNER_KEY] == corpus
        assert _session[annotations_mod.ANNOTATIONS_STATE_KEY] == {}
        assert app.annotations_owner(corpus) == corpus

    def test_a_missing_corpus_opened_first_leaves_unassigned_entries_to_the_demo(
        self, _session
    ):
        """A cache's unassigned entries are adopted only once the load has said
        what is shown: a corpus that isn't there is shown as the demo, so the
        demo takes them, not the corpus' name."""
        import scanpath_studio.dataio.annotations as annotations_mod
        from scanpath_studio.ui import app, dataset_registry

        corpus = "Some corpus"
        orphans = [{"participant_id": "p1", "trial_id": "t1", "star": True}]
        annotations_mod.restore_payload(_session, {"unassigned": orphans})
        # `app.main`'s order: activate before the load, without adopting …
        annotations_mod.activate_dataset(
            _session, app.annotations_owner(corpus), adopt=False
        )
        # … then the loader reports the stand-in.
        _session[dataset_registry.PLACEHOLDER_SHOWN_KEY] = True
        app._file_annotations_under_shown_dataset(corpus)
        assert _session[annotations_mod.OWNER_KEY] == app.DEMO_CHOICE
        assert set(_session[annotations_mod.ANNOTATIONS_STATE_KEY]) == {("p1", "t1")}
        assert annotations_mod.store_for(_session, corpus) == {}
        assert app._annotations_dataset(corpus) == app.DEMO_CHOICE

    def test_a_freed_label_can_be_used_by_a_new_upload(self, _session):
        from scanpath_studio.dataio.dataset_identity import dataset_share_id
        from scanpath_studio.ui import wizard

        self._store(_session, self.NAME)
        original_id = dataset_share_id(_session, self.NAME)
        assert wizard.rename_dataset(self.NAME, "Pilot") == "Pilot"
        token = wizard.new_dataset_token(wizard.safe_dataset_name(self.NAME))
        assert token != self.NAME
        _session["_datasets"][token] = {"words": "Another dataset"}
        assert dataset_share_id(_session, token) != original_id
        assert wizard.app.dataset_display_name(token) == self.NAME
        assert wizard.app.dataset_display_name(self.NAME) == "Pilot"

    def test_saving_an_authored_draft_takes_its_annotations(self, _session):
        """The draft's annotations were made on the scanpath being
        saved, so they move to the saved dataset's name."""
        import scanpath_studio.dataio.annotations as annotations_mod
        from scanpath_studio.ui import app

        _session["data_source_choice"] = app.AUTHOR_CHOICE
        annotations_mod.activate_dataset(_session, app.AUTHOR_CHOICE)
        _session[annotations_mod.ANNOTATIONS_STATE_KEY][("p1", "t1")] = {
            "star": True,
            "tags": [],
            "note": "",
        }
        app._save_authored_dataset("My reading", {"words": None})
        assert "My reading" in _session["_datasets"]
        assert _session[annotations_mod.OWNER_KEY] == "My reading"
        assert not annotations_mod.activate_dataset(_session, "My reading")
        assert set(_session[annotations_mod.ANNOTATIONS_STATE_KEY]) == {("p1", "t1")}
        assert annotations_mod.store_for(_session, app.AUTHOR_CHOICE) == {}

    def test_rename_is_a_field_on_the_editor_and_nowhere_else(self):
        """One rename — ✏️ Edit dataset's **Name** — and no rename
        button on the rows or beside the heading."""
        import pandas as pd

        from scanpath_studio import api
        from scanpath_studio.dataio.data import load_sample_data

        words, fixations = api.load_scanpath_data(
            *load_sample_data(), names="canonical"
        )
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["_datasets"] = {
            self.NAME: {
                "words": words,
                "fixations": fixations,
                "raw_gaze": pd.DataFrame(),
                "filter_fields": [],
                "composite_trial_columns": [],
            }
        }
        at.session_state["data_source_choice"] = self.NAME
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert not [b.key for b in at.button if "rename" in str(b.key)]


@pytest.mark.timeout(300)
class TestBuiltInRecordingSetupOverride:
    """A built-in dataset's Recording setup is editable on ✏️ Edit dataset —
    the upload's form, saved as the user's own setup for that dataset behind
    ✅ Save changes, never rewriting what the corpus declares, and put back
    when another dataset is opened."""

    PREFIX = "edit_src_Bundled demo_setup"

    @staticmethod
    def _run(at):
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

    def _open(self, at):
        at.button(key="data_edit_current").click()
        self._run(at)

    def _overrides(self, at) -> dict:
        from scanpath_studio.shared.constants import DATASET_SETUP_OVERRIDES_KEY

        try:
            return dict(at.session_state[DATASET_SETUP_OVERRIDES_KEY] or {})
        except KeyError:
            return {}

    def test_save_reads_a_setup_change_made_with_the_click(self):
        """✅ Save changes keeps a Recording setup change that reaches the app
        in the same message as the click."""
        from scanpath_studio.shared.constants import DEMO_CHOICE
        from scanpath_studio.ui.wizard import _GEOM_KNOW

        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = DEMO_CHOICE
        self._run(at)
        self._open(at)
        at.segmented_control(
            key=editor_key(at, f"{self.PREFIX}_geometry_mode")
        ).set_value(_GEOM_KNOW)
        at.button(key="builtin_mapping_save").click()
        self._run(at)
        assert self._overrides(at)[DEMO_CHOICE]["provenance"]["geometry"] == (
            "measured"
        )

    def test_save_cancel_switch_and_reset(self):
        from scanpath_studio.shared.constants import DEMO_CHOICE, SYNTHETIC_CHOICE
        from scanpath_studio.ui.wizard import _GEOM_KNOW

        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = DEMO_CHOICE
        self._run(at)
        self._open(at)
        # The upload's form, not a read-only summary.
        assert (
            at.segmented_control(
                key=editor_key(at, f"{self.PREFIX}_geometry_mode")
            ).value
            != _GEOM_KNOW
        )
        # An untouched Save saves no setup of the user's.
        at.button(key="builtin_mapping_save").click()
        self._run(at)
        assert DEMO_CHOICE not in self._overrides(at)

        # A change that is cancelled is gone, and gone from the next edit too.
        self._open(at)
        at.segmented_control(
            key=editor_key(at, f"{self.PREFIX}_geometry_mode")
        ).set_value(_GEOM_KNOW)
        self._run(at)
        assert at.session_state["_remap_builtin_setup_dirty"] is True
        at.button(key="dataset_editor_close").click()
        self._run(at)
        at.button(key="dataset_editor_leave_confirm").click()
        self._run(at)
        self._open(at)
        assert (
            at.segmented_control(
                key=editor_key(at, f"{self.PREFIX}_geometry_mode")
            ).value
            != _GEOM_KNOW
        )
        assert DEMO_CHOICE not in self._overrides(at)

        # A saved change is this dataset's own setup, on the figure at once.
        at.segmented_control(
            key=editor_key(at, f"{self.PREFIX}_geometry_mode")
        ).set_value(_GEOM_KNOW)
        self._run(at)
        at.number_input(key=editor_key(at, f"{self.PREFIX}_monitor_mm")).set_value(
            400.0
        )
        self._run(at)
        at.number_input(key=editor_key(at, f"{self.PREFIX}_screen_w")).set_value(1920)
        self._run(at)
        at.button(key="builtin_mapping_save").click()
        self._run(at)
        saved = self._overrides(at)[DEMO_CHOICE]
        assert saved["monitor_width_mm"] == 400.0
        assert saved["provenance"]["geometry"] == "measured"
        assert at.session_state["global_monitor_width_mm"] == 400.0
        assert at.session_state["global_canvas_width"] == 1920

        # Another dataset does not inherit it; coming back brings it back.
        at.session_state["data_source_choice"] = SYNTHETIC_CHOICE
        self._run(at)
        assert at.session_state["global_monitor_width_mm"] == 597.0
        # The synthetic trial declares no screen, so nothing snaps it: what it
        # shows is what the figure held before the demo's own setup.
        assert at.session_state["global_canvas_width"] == 2560
        assert list(self._overrides(at)) == [DEMO_CHOICE]
        at.session_state["data_source_choice"] = DEMO_CHOICE
        self._run(at)
        assert at.session_state["global_monitor_width_mm"] == 400.0

        # Reset to the corpus's setup, saved: the corpus' declared setup again.
        self._open(at)
        at.button(key="edit_src_Bundled demo_reset").click()
        self._run(at)
        assert (
            at.segmented_control(
                key=editor_key(at, f"{self.PREFIX}_geometry_mode")
            ).value
            != _GEOM_KNOW
        )
        at.button(key="builtin_mapping_save").click()
        self._run(at)
        assert DEMO_CHOICE not in self._overrides(at)
        assert at.session_state["global_monitor_width_mm"] == 597.0


@pytest.mark.timeout(240)
class TestBuiltInEditorSavesItsMapping:
    """A built-in dataset's ✏️ Edit dataset screen ends in ✅ Save
    changes like an upload's. Its mapping panels are a draft while the editor is
    open — the dataset keeps its mapping until Save, and ✕ Cancel discards."""

    KEY = "col_map_fix_timestamp"

    def _editing(self):
        from scanpath_studio.shared.constants import DEMO_CHOICE

        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["data_source_choice"] = DEMO_CHOICE
        pin_data_view(at)
        at.run(timeout=90)
        at.button(key="data_edit_current").click()
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        return at

    def _edit_timestamp(self, at) -> str:
        box = at.selectbox(key=editor_key(at, self.KEY))
        before = box.value
        other = "CURRENT_FIX_END"
        assert other in box.options and other != before
        box.set_value(other)
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        return before, other

    @staticmethod
    def _applied(at) -> str:
        return at.session_state["_active_column_mapping"]["fixations"]["timestamp"]

    def test_an_edit_waits_for_save_changes(self):
        at = self._editing()
        before, other = self._edit_timestamp(at)
        assert self._applied(at) == before  # still the dataset's mapping
        assert at.session_state["_remap_dirty"] is True
        at.button(key="builtin_mapping_save").click()
        pin_data_view(at)
        at.run(timeout=90)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert self._applied(at) == other
        assert "_dataset_editor_open" not in at.session_state
        assert any("Your changes are saved" in str(s.value) for s in at.success)

    def test_cancel_puts_the_mapping_keys_back(self, monkeypatch):
        """✕ Cancel's restore, driven directly: the Leave button sits in a
        dialog, whose return-value click AppTest does not replay. The restore
        is parked for the next run, which applies it before the panels draw."""
        from scanpath_studio.ui import app

        state = {"col_map_fix_timestamp": "CURRENT_FIX_START", "other": 1}
        monkeypatch.setattr(app.st, "session_state", state)
        state[app.BUILTIN_MAPPING_PENDING_KEY] = {"fixations": {"timestamp": "A"}}
        app.hold_builtin_mapping("src")
        assert not app.builtin_mapping_is_dirty("src")
        state["col_map_fix_timestamp"] = "CURRENT_FIX_END"
        state["col_map_fix_new"] = "x"
        state[app.BUILTIN_MAPPING_PENDING_KEY] = {"fixations": {"timestamp": "B"}}
        assert app.builtin_mapping_is_dirty("src")
        assert app.held_builtin_mapping("src") == {"fixations": {"timestamp": "A"}}
        assert app.held_builtin_mapping("another source") is None
        # Scaffolding is never held: the wizard's file, a cell's confirm button.
        state["col_map_fix_upload"] = object()
        state["col_map_fix_timestamp_cell_confirm"] = False
        app._discard_builtin_mapping_edit()
        assert app.BUILTIN_MAPPING_HELD_KEY not in state
        # Parked, then applied by the next run of the same source only.
        app.restore_builtin_mapping("another source")
        assert state["col_map_fix_timestamp"] == "CURRENT_FIX_END"
        app._discard_builtin_mapping_edit()  # nothing is held now: a no-op
        state[app.BUILTIN_MAPPING_RESTORE_KEY] = {
            "source": "src",
            "keys": {"col_map_fix_timestamp": "CURRENT_FIX_START"},
        }
        app.restore_builtin_mapping("src")
        assert state["col_map_fix_timestamp"] == "CURRENT_FIX_START"
        assert "col_map_fix_new" not in state
        assert "col_map_fix_upload" in state
        assert "col_map_fix_timestamp_cell_confirm" in state


@pytest.mark.timeout(90)
class TestUnmappedRawDataView:
    """When a required column is unmapped, the app must show the raw uploaded
    data (so the user can pick the mapping) instead of halting."""

    def test_raw_data_shown_when_mapping_incomplete(self, monkeypatch):
        import pandas as pd

        from scanpath_studio.ui import app

        # A words table whose columns match neither a word id nor box
        # coordinates. Injected through the per-table upload seam (AppTest
        # can't drive st.file_uploader); the Words table group gets it, the others
        # stay empty.
        raw_words = pd.DataFrame(
            {"reader": ["r0", "r0"], "stim": ["b0", "b0"], "token": ["Um", "das"]}
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                raw_words if kw["state_prefix"] == "col_map_words" else pd.DataFrame()
            ),
        )

        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        # Past the setup wizard (collapsed "Data & mapping" panel), an incomplete
        # mapping still surfaces the raw data so the user can fix it. The raw
        # tables show on the 🗂️ Data page.
        at.session_state["setup_complete"] = True
        pin_data_view(at)
        at.run(timeout=60)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The guidance banner names the missing field…
        warnings = " ".join(w.value for w in at.warning)
        assert "column mapping" in warnings.lower()
        assert "Word ID" in warnings
        # …and the raw uploaded table is rendered so the user can inspect it.
        frames = [df.value for df in at.dataframe]
        assert any(list(f.columns) == ["reader", "stim", "token"] for f in frames), (
            "raw uploaded columns should be visible in the Raw Data tab"
        )

    def test_a_public_dataset_on_this_computer_is_in_the_picker(self, monkeypatch):
        """A public corpus whose files are here is offered in the flat source
        picker like any other dataset (its own tagged entry); one that isn't
        is not, and is found in the Dataset library instead."""
        from scanpath_studio.dataio import onestop, potec
        from scanpath_studio.ui import dataset_registry

        monkeypatch.delenv("SCANPATH_PUBLIC_DATASETS", raising=False)
        monkeypatch.setattr(potec, "potec_present", lambda root: True)
        monkeypatch.setattr(onestop, "onestop_present", lambda *a, **k: False)
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        source = [s for s in at.selectbox if s.key == "data_source_picker"]
        assert source, "data source picker not found"
        # Options are formatted labels like "🌐 PoTeC".
        assert "🌐 PoTeC" in source[0].options
        regimes = [
            spec["short"]
            for label, spec in dataset_registry.public_dataset_registry().items()
            if label != POTEC_CHOICE
        ]
        assert not any(any(s in o for s in regimes) for o in source[0].options)

    def test_public_datasets_hidden_when_disabled(self, monkeypatch):
        """Setting SCANPATH_PUBLIC_DATASETS=0 hides the public corpora."""
        from scanpath_studio.ui import dataset_registry

        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "0")
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        source = [s for s in at.selectbox if s.key == "data_source_picker"]
        assert source, "data source picker not found"
        shorts = [
            spec["short"]
            for spec in dataset_registry.public_dataset_registry().values()
        ]
        assert not any(any(s in o for s in shorts) for o in source[0].options)

    def test_potec_source_renders(self, monkeypatch):
        """Public datasets → PoTeC loads through the same pipeline as an upload.

        SCANPATH_PUBLIC_DATASETS is set explicitly, so the test does not depend
        on the default."""
        import pandas as pd

        from scanpath_studio.dataio import potec
        from scanpath_studio.ui import dataset_registry

        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
        words = pd.DataFrame(
            {
                "aoi": [1, 2],
                "start_x": [80.0, 115.0],
                "start_y": [21.0, 21.0],
                "end_x": [115.0, 189.0],
                "end_y": [99.0, 99.0],
                "word": ["Um", "null"],
                "text_id": ["b0", "b0"],
                "line": [1, 1],
            }
        )
        fixations = pd.DataFrame(
            {
                "reader_id": [0, 0],
                "text_id": ["b0", "b0"],
                "fixation_duration": [210, 190],
                "fixation_index": [1, 2],
                "word_index_in_text": [1, 2],
                "x": [97.5, 152.0],
                "y": [60.0, 60.0],
            }
        )
        monkeypatch.setattr(
            potec, "potec_raw_frames", lambda *a, **k: (words, fixations)
        )
        # Pretend the corpus is already on disk so the loader takes the real load
        # path (no Download button) instead of falling back to the demo.
        monkeypatch.setattr(potec, "potec_present", lambda *a, **k: True)

        at = _make_apptest()
        # Each public corpus is a first-class entry in the flat source picker
        # — select PoTeC by its registry label (the option token).
        potec_key = next(
            k for k in dataset_registry.PUBLIC_DATASET_REGISTRY if "PoTeC" in k
        )
        at.session_state["data_source_choice"] = potec_key
        at.run(timeout=60)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        # The flat picker carries the corpus token; selecting it resolves to the
        # public source with the corpus on public_dataset_choice.
        source = next(s for s in at.selectbox if s.key == "data_source_picker")
        assert source.value == potec_key
        assert at.session_state["public_dataset_choice"] == potec_key

    def test_public_dataset_normalize_failure_is_shown_on_overview(self, monkeypatch):
        """A public corpus whose raw frames load but whose normalization raises
        names itself and the reason on the 🗂️ Data overview.

        Rendered only into the ✏️ Edit dataset screen, which is hidden until
        opened, the rejection would leave the overview reading "Not loaded"
        and nothing else.
        """
        import pandas as pd

        from scanpath_studio.dataio import potec
        from scanpath_studio.ui import app, dataset_registry

        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
        words = pd.DataFrame(
            {
                "aoi": [1, 2],
                "start_x": [80.0, 115.0],
                "start_y": [21.0, 21.0],
                "end_x": [115.0, 189.0],
                "end_y": [99.0, 99.0],
                "word": ["Um", "null"],
                "text_id": ["b0", "b0"],
                "line": [1, 1],
            }
        )
        fixations = pd.DataFrame(
            {
                "reader_id": [0, 0],
                "text_id": ["b0", "b0"],
                "fixation_duration": [210, 190],
                "fixation_index": [1, 2],
                "word_index_in_text": [1, 2],
                "x": [97.5, 152.0],
                "y": [60.0, 60.0],
            }
        )
        monkeypatch.setattr(
            potec, "potec_raw_frames", lambda *a, **k: (words, fixations)
        )
        monkeypatch.setattr(potec, "potec_present", lambda *a, **k: True)
        message = "Multipart reports contain orphan screens: no words for ['p2']"
        normalize = uploads.normalize_pair

        def _reject_potec(words_df, word_schema, fixations_df, fixation_schema):
            # Only the PoTeC frames are rejected; the demo still normalizes.
            if "aoi" in words_df.columns:
                raise ValueError(message)
            return normalize(words_df, word_schema, fixations_df, fixation_schema)

        monkeypatch.setattr(uploads, "normalize_pair", _reject_potec)

        at = _make_apptest()
        potec_key = next(
            k for k in dataset_registry.PUBLIC_DATASET_REGISTRY if "PoTeC" in k
        )
        at.session_state["data_source_choice"] = potec_key
        pin_data_view(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        def _errors_under(node, key, inside=False):
            for child in getattr(node, "children", {}).values():
                here = inside or getattr(child, "key", None) == key
                if here and type(child).__name__ == "Error":
                    yield child.value
                yield from _errors_under(child, key, here)

        shown = list(_errors_under(at._tree, "data_overview"))
        name = dataset_registry.dataset_display_name(potec_key)
        assert any(name in e and message in e for e in shown), shown

        # The way back still works: the demo loads and the error is gone.
        next(b for b in at.button if b.key == "dataset_load_failure_demo").click()
        pin_data_view(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["data_source_choice"] == app.DEMO_CHOICE
        assert not list(_errors_under(at._tree, "data_overview"))

    def test_each_public_dataset_loader_ui_renders(self, monkeypatch, tmp_path):
        """Every corpus loader's access UI renders without error when its data
        directory is absent: a Data-directory input, an Expected-files expander,
        and a found/missing status (Download for the downloadable corpora), then
        a graceful fall back to the demo. Exercises the real loaders (not the
        monkeypatched ones the other tests use)."""
        from scanpath_studio.ui import app, dataset_registry

        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
        # Point every corpus' default data directory at an empty tmp path so the
        # "directory is absent" premise holds regardless of local cache. Without
        # this, a dev machine that has already downloaded a corpus (e.g. OneStop
        # to data/OneStop) would load the full report — tens–hundreds of MB — and
        # blow the class timeout, since the loader reads the real default dir.
        empty_corpus_folders(monkeypatch, tmp_path)
        for label in dataset_registry.public_dataset_registry():
            at = _make_apptest()
            at.session_state["data_source_choice"] = app.PUBLIC_DATASETS_CHOICE
            at.session_state["public_dataset_choice"] = label
            at.run(timeout=60)

            assert not at.exception, f"{label}: {at.exception}"
            assert at.error == [], f"{label}: {[e.value for e in at.error]}"
            dir_inputs = [t for t in at.text_input if t.label == "Data directory"]
            assert dir_inputs, f"{label}: expected a Data directory input"
        # PoTeC + OneStop are downloadable → a Download button is offered when the
        # files are absent.
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.PUBLIC_DATASETS_CHOICE
        at.session_state["public_dataset_choice"] = next(
            k for k in dataset_registry.public_dataset_registry() if "PoTeC" in k
        )
        at.run(timeout=60)
        assert any("Download" in b.label for b in at.button), (
            "expected a Download button"
        )

    def test_switching_public_dataset_sources_still_clears_filters(self, monkeypatch):
        """Ordinary cross-source switching between built-in public corpora
        clears the filters too — a filter set under one registry corpus does
        not survive a switch to a different one."""
        import pandas as pd

        from scanpath_studio.ui import app, dataset_registry

        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
        words = pd.DataFrame(
            {
                "trial_id": ["t1", "t1"],
                "text_id": ["t1", "t1"],
                "word_idx": [0, 1],
                "word": ["a", "b"],
                "left": [100.0, 140.0],
                "right": [140.0, 180.0],
                "top": [50.0, 50.0],
                "bottom": [80.0, 80.0],
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2", "p2"],
                "trial_id": ["t1", "t1", "t1", "t1"],
                "x": [110.0, 150.0, 110.0, 150.0],
                "y": [60.0, 60.0, 60.0, 60.0],
                "duration": [200.0, 180.0, 200.0, 180.0],
                "word_idx": [0, 1, 0, 1],
            }
        )
        potec_key = next(
            k for k in dataset_registry.PUBLIC_DATASET_REGISTRY if "PoTeC" in k
        )
        onestop_key = ONESTOP_REGIME_CHOICES["ordinary"]
        for key in (potec_key, onestop_key):
            monkeypatch.setitem(
                dataset_registry.PUBLIC_DATASET_REGISTRY[key],
                "loader",
                lambda *_slots: (words, fixations),
            )
            # These stand-in frames are not PoTeC's, so its schema can't map them.
            monkeypatch.delitem(
                dataset_registry.PUBLIC_DATASET_REGISTRY[key],
                "declared_schemas",
                raising=False,
            )

        at = _make_apptest()
        at.session_state["data_source_choice"] = app.PUBLIC_DATASETS_CHOICE
        at.session_state["public_dataset_choice"] = potec_key
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        part = next(
            m for m in at.multiselect if m.key == editor_key(at, "filter_participants")
        )
        part.set_value(["p1"])
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["filter_participants"] == ["p1"]

        # Mirrors a real click on the flat source picker: `data_source_choice`
        # carries the concrete registry label directly, not
        # `PUBLIC_DATASETS_CHOICE` — that constant only appears pre-healing, on
        # a legacy/first-ever selection, which the first run above already
        # resolved away. Leaving it unset here would let `resolve_data_source`'s
        # healing step re-publish the *old* `public_dataset_choice` from the
        # stale `data_source_choice`, masking the switch entirely.
        at.session_state["data_source_choice"] = onestop_key
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["public_dataset_choice"] == onestop_key
        assert at.session_state["filter_participants"] == []

    def test_public_dataset_canvas_snaps_to_its_monitor(self, monkeypatch):
        """Selecting a public dataset snaps the canvas to its registered monitor,
        even when a previous source left a stale canvas in session state.

        With ``setdefault`` a returning session would keep an old canvas, so a
        corpus' monitor update (e.g. PoTeC → 1680x1050) would never show and
        the scanpath would render off-scale."""
        import pandas as pd

        from scanpath_studio.ui import app, dataset_registry

        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
        words = pd.DataFrame(
            {
                "trial_id": ["Lit_X_1__page_01", "Lit_X_1__page_01"],
                "text_id": ["Lit_X_1", "Lit_X_1"],
                "word_idx": [0, 1],
                "word": ["a", "b"],
                "left": [100.0, 140.0],
                "right": [140.0, 180.0],
                "top": [50.0, 50.0],
                "bottom": [80.0, 80.0],
            }
        )
        fixations = pd.DataFrame(
            {
                "participant_id": ["001_ZH_CH_1_ET1"] * 2,
                "trial_id": ["Lit_X_1__page_01"] * 2,
                "location_x": [110.0, 150.0],
                "location_y": [60.0, 60.0],
                "duration": [200.0, 180.0],
                "onset": [0.0, 200.0],
                "word_idx": [0, 1],
            }
        )
        potec_key = next(
            k for k in dataset_registry.PUBLIC_DATASET_REGISTRY if "PoTeC" in k
        )
        monkeypatch.setitem(
            dataset_registry.PUBLIC_DATASET_REGISTRY[potec_key],
            "loader",
            # Loaders take the location_host sub-slot.
            lambda *_slots: (words, fixations),
        )
        # These stand-in frames are not PoTeC's, so its schema can't map them.
        monkeypatch.delitem(
            dataset_registry.PUBLIC_DATASET_REGISTRY[potec_key], "declared_schemas"
        )
        monitor = dataset_registry.PUBLIC_DATASET_REGISTRY[potec_key]["monitor"]

        at = _make_apptest()
        # Simulate a returning session: a stale canvas seeded by a *different* source.
        at.session_state["global_canvas_width"] = 1310
        at.session_state["global_canvas_height"] = 991
        at.session_state["_canvas_seeded_for"] = (app.PUBLIC_DATASETS_CHOICE, "other")
        at.session_state["data_source_choice"] = app.PUBLIC_DATASETS_CHOICE
        at.session_state["public_dataset_choice"] = potec_key
        at.run(timeout=60)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert (
            at.session_state["global_canvas_width"],
            at.session_state["global_canvas_height"],
        ) == monitor

    def test_switching_public_datasets_re_proposes_mapping(self, monkeypatch):
        """Switching PoTeC → another corpus must re-propose each corpus' mapping.

        If the `col_map_*` widget keys persisted across the source switch,
        PoTeC's Trial → `text_id` would stick to the next corpus (which also has
        a `text_id` column, so the stale-column reset would not catch it). Its
        per-page `trial_id` would then be ignored and every page would collapse
        into one stimulus-level trial."""
        import pandas as pd

        from scanpath_studio.ui import dataset_registry

        monkeypatch.setenv("SCANPATH_PUBLIC_DATASETS", "1")
        # PoTeC-shaped frames: trial == text_id (so its auto-mapping picks text_id).
        potec_w = pd.DataFrame(
            {
                "aoi": [1, 2],
                "start_x": [80.0, 115.0],
                "start_y": [21.0, 21.0],
                "end_x": [115.0, 189.0],
                "end_y": [99.0, 99.0],
                "word": ["Um", "null"],
                "text_id": ["b0", "b0"],
                "line": [1, 1],
            }
        )
        potec_f = pd.DataFrame(
            {
                "reader_id": [0, 0],
                "text_id": ["b0", "b0"],
                "fixation_duration": [210, 190],
                "fixation_index": [1, 2],
                "word_index_in_text": [1, 2],
                "x": [97.5, 152.0],
                "y": [60.0, 60.0],
            }
        )
        # Per-page frames: trial is the per-page id; text_id is the stimulus.
        paged_w = pd.DataFrame(
            {
                "trial_id": ["X__page_01", "X__page_02"],
                "text_id": ["X", "X"],
                "word_idx": [0, 0],
                "word": ["a", "b"],
                "left": [100.0, 100.0],
                "right": [140.0, 140.0],
                "top": [50.0, 50.0],
                "bottom": [80.0, 80.0],
            }
        )
        paged_f = pd.DataFrame(
            {
                "participant_id": ["001_ZH_CH_1_ET1"] * 2,
                "trial_id": ["X__page_01", "X__page_02"],
                "text_id": ["X", "X"],
                "location_x": [110.0, 110.0],
                "location_y": [60.0, 60.0],
                "duration": [200.0, 180.0],
                "onset": [0.0, 200.0],
                "word_idx": [0, 0],
            }
        )
        potec_key = next(
            k for k in dataset_registry.PUBLIC_DATASET_REGISTRY if "PoTeC" in k
        )
        onestop_key = ONESTOP_REGIME_CHOICES["ordinary"]
        monkeypatch.setitem(
            dataset_registry.PUBLIC_DATASET_REGISTRY[potec_key],
            "loader",
            lambda *_slots: (potec_w, potec_f),
        )
        monkeypatch.setitem(
            dataset_registry.PUBLIC_DATASET_REGISTRY[onestop_key],
            "loader",
            lambda *_slots: (paged_w, paged_f),
        )

        at = _make_apptest()
        at.run(timeout=120)  # bundled demo
        # Each corpus is a first-class entry in the flat picker — switch by
        # setting the corpus token directly (no separate Public/Dataset two-step).
        at.session_state["data_source_choice"] = potec_key
        at.run(timeout=120)  # PoTeC maps Trial → text_id
        at.session_state["data_source_choice"] = onestop_key
        at.run(timeout=120)  # switch to the per-page corpus

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The picker's label carries the active sort key, so match the
        # stem rather than the whole string.
        picker = next(
            (s for s in at.selectbox if s.label.startswith("Select trial")), None
        )
        opts = list(picker.options) if picker is not None else []
        # Two per-page trials, not collapsed into one stimulus-level trial.
        assert len(opts) == 2, f"expected 2 per-page trials, got {opts}"
        assert all("· page" in o for o in opts), opts


class TestGroupedUploadMapping:
    """Upload source: each table's mapping renders under its own upload box, and
    raw gaze is a first-class peer (its mapping panel is always available)."""

    def test_upload_renders_all_three_mapping_panels(self, monkeypatch):
        import pandas as pd

        from scanpath_studio.ui import app

        # Inject the bundled raw frames through the per-table upload seam.
        sample_words, sample_fix = app.load_sample_data()
        sample_rg = read_sample_raw_gaze().head(100)
        frames = {
            "col_map_words": sample_words,
            "col_map_fix": sample_fix,
            "col_map_raw_gaze": sample_rg,
        }
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: frames.get(kw["state_prefix"], pd.DataFrame()),
        )

        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=60)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error: {[e.value for e in at.error]}"
        # Each table gets its own Participant picker (a multiselect);
        # raw gaze keeps its own participant mapping (a selectbox). All three
        # present tables get mapped.
        sel_keys = rendered_keys(at, at.selectbox)
        multi_keys = rendered_keys(at, at.multiselect)
        assert "col_map_fix_participant" in multi_keys
        assert "col_map_raw_gaze_participant" in sel_keys
        # The shared pick is mirrored into each present table's per-table key.
        assert "col_map_words_participant" in at.session_state
        assert "col_map_fix_participant" in at.session_state
        # Required per-table column mappings render too.
        assert "col_map_fix_duration" in sel_keys
        assert "col_map_words_word_id" in sel_keys

    def test_words_only_upload_renders(self, monkeypatch):
        # Single-report upload: only a Words table — the missing fixations
        # side becomes a canonical empty frame and the app still renders.
        import pandas as pd

        from scanpath_studio.ui import app

        sample_words, _ = app.load_sample_data()
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                sample_words
                if kw["state_prefix"] == "col_map_words"
                else pd.DataFrame()
            ),
        )

        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=60)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error: {[e.value for e in at.error]}"
        sel_keys = rendered_keys(at, at.selectbox)
        multi_keys = rendered_keys(at, at.multiselect)
        # The Words table mapping renders (its Participant multiselect + the word
        # column mapping); the (un-uploaded) Fixations table gets no mapping, and
        # the app got past mapping (no unmapped-view warning).
        assert "col_map_words_participant" in multi_keys
        assert "col_map_words_word_id" in sel_keys
        assert "col_map_fix_duration" not in sel_keys
        assert "col_map_fix_participant" not in at.session_state
        warnings = " ".join(w.value for w in at.warning)
        assert "Finish the column mapping" not in warnings

    def test_raw_gaze_only_renders(self, monkeypatch):
        # A raw-gaze-only dataset (no words, no fixations) must load and render
        # the gaze instead of falling back to the demo or halting on "no data".
        import pandas as pd

        from scanpath_studio.ui import app

        sample_rg = read_sample_raw_gaze().head(100)
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                sample_rg
                if kw["state_prefix"] == "col_map_raw_gaze"
                else pd.DataFrame()
            ),
        )

        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state["setup_complete"] = True  # past the setup wizard
        at.run(timeout=60)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error: {[e.value for e in at.error]}"
        keys = rendered_keys(at, at.selectbox)
        # Raw-gaze mapping rendered; words/fixations did not; and the app neither
        # halted on "no data" nor fell back to the demo.
        assert "col_map_raw_gaze_participant" in keys
        assert "col_map_words_participant" not in keys
        warnings = " ".join(w.value for w in at.warning)
        assert "No data after filtering" not in warnings
        # The raw-gaze overlay is defaulted on so the Interactive Plot isn't blank.
        assert at.session_state["global_show_raw_gaze"] is True


def _box_mapping_script():
    """Render only the Words table column-mapping panel for an edges-format table,
    stashing the resulting mapping in session_state for assertions."""
    import pandas as pd
    import streamlit as st

    from scanpath_studio.dataio.data import propose_word_schema
    from scanpath_studio.ui.mapping_ui import WORD_FIELD_SPECS, column_mapping_ui

    df = pd.DataFrame(
        {
            "participant_id": ["p1"],
            "trial_id": ["t1"],
            "IA_ID": [1],
            "IA_LEFT": [100],
            "IA_RIGHT": [150],
            "IA_TOP": [50],
            "IA_BOTTOM": [100],
        }
    )
    st.session_state["_box_mapping"] = column_mapping_ui(
        df,
        table_label="Words table",
        state_key_prefix="col_map_words",
        field_specs=WORD_FIELD_SPECS,
        proposed=propose_word_schema(df),
    )


class TestColumnMappingBoxWidget:
    """The Words table box mapping shows one coordinate-format radio + 4 fields, yet
    still returns all eight box keys (the inactive four set to None)."""

    def test_edges_default_and_full_mapping(self):
        from scanpath_studio.ui.mapping_ui import BOX_FORMAT_EDGES

        at = AppTest.from_function(_box_mapping_script).run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        box_radios = [
            r for r in at.radio if r.key == editor_key(at, "col_map_words_box_format")
        ]
        assert box_radios, "box-format radio not rendered"
        assert box_radios[0].value == BOX_FORMAT_EDGES

        mapping = at.session_state["_box_mapping"]
        assert mapping["left"] == "IA_LEFT"
        assert mapping["right"] == "IA_RIGHT"
        assert mapping["top"] == "IA_TOP"
        assert mapping["bottom"] == "IA_BOTTOM"
        assert mapping["x"] is None and mapping["y"] is None
        assert mapping["width"] is None and mapping["height"] is None

    def test_switching_to_origin_drops_edge_columns(self):
        from scanpath_studio.ui.mapping_ui import BOX_FORMAT_ORIGIN

        at = AppTest.from_function(_box_mapping_script).run(timeout=30)
        box_radio = next(
            r for r in at.radio if r.key == editor_key(at, "col_map_words_box_format")
        )
        box_radio.set_value(BOX_FORMAT_ORIGIN)
        at.run(timeout=30)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        mapping = at.session_state["_box_mapping"]
        # After the switch the origin fields are the active four (None here —
        # this table has no x/y/w/h columns), and the edge keys are unmapped.
        assert mapping["left"] is None and mapping["right"] is None
        assert mapping["top"] is None and mapping["bottom"] is None


@pytest.mark.timeout(90)
class TestSampleReading:
    def test_import_from_the_invitation_opens_the_form_without_starting_a_guide(self):
        at = _make_apptest().run(timeout=45)
        assert not at.exception, at.exception
        at.button(key="sample_invitation_import").click().run(timeout=45)
        assert not at.exception, at.exception
        assert at.session_state["_show_upload_wizard"]
        assert not any(b.key == "wizard_sp_next" for b in at.button)
        at.session_state["wizard_setup_help"] = True
        at.run(timeout=45)
        at.button(key="wizard_guide_replay").click().run(timeout=45)
        assert not at.session_state["wizard_setup_help"]
        assert at.session_state["tour_mode"] == "wizard"
        assert at.button(key="wizard_sp_next")
        at.button(key="wizard_sp_exit").click().run(timeout=45)
        assert at.session_state["_show_upload_wizard"]

    @pytest.mark.parametrize("start", ["data", "corpus"])
    def test_replaying_a_sample_from_another_view_returns_to_that_view(self, start):
        from scanpath_studio.shared.constants import (
            VIEW_CORPUS,
            VIEW_DATA,
            VIEW_SCANPATH,
        )

        view = VIEW_DATA if start == "data" else VIEW_CORPUS
        at = _make_apptest()
        pin_view(at, view)
        at.run(timeout=45)
        assert not at.exception, at.exception
        assert not any(b.key == "sample_invitation_replay" for b in at.button)
        _replay_tour(at)
        assert at.session_state["main_nav"] == VIEW_SCANPATH
        assert at.session_state["single_animate"]
        at.button(key="tour_sp_close").click().run(timeout=45)
        assert not at.exception, at.exception
        assert at.session_state["main_nav"] == view
        assert not at.session_state["single_animate"]

    @pytest.mark.parametrize("start", ["heatmap", "saccades_only"])
    def test_sample_replay_shows_fixations_and_restores_the_original_layers(
        self, start
    ):
        at = _make_apptest().run(timeout=45)
        if start == "heatmap":
            at.button(key="viz_view_heatmap").click().run(timeout=45)
        else:
            at.toggle(key=editor_key(at, "single_animate")).set_value(True).run(
                timeout=45
            )
            at.toggle(key=editor_key(at, "global_show_fixations")).set_value(False).run(
                timeout=45
            )
        assert not at.toggle(key=editor_key(at, "global_show_fixations")).value
        assert at.toggle(key=editor_key(at, "global_show_saccades")).value == (
            start == "saccades_only"
        )

        _replay_tour(at)
        assert not at.exception, at.exception
        assert at.session_state["single_animate"]
        assert at.toggle(key=editor_key(at, "global_show_fixations")).value
        at.button(key="tour_sp_close").click().run(timeout=45)
        assert not at.exception, at.exception
        assert not at.toggle(key=editor_key(at, "global_show_fixations")).value
        assert at.toggle(key=editor_key(at, "global_show_saccades")).value == (
            start == "saccades_only"
        )
        assert at.session_state["single_animate"] == (start == "saccades_only")

    def test_switching_datasets_ends_the_sample_guide(self):
        at = _make_apptest()
        made_up_study.open_in(at, select=False)
        at.run(timeout=45)
        at.button(key="sample_invitation_replay").click().run(timeout=45)
        at.selectbox(key="data_source_picker").select(made_up_study.NAME).run(
            timeout=45
        )
        assert not at.exception, at.exception
        assert at.session_state["data_source_choice"] == made_up_study.NAME
        assert not any(b.key == "tour_sp_next" for b in at.button)

    @pytest.mark.parametrize("replaying", [False, True])
    def test_an_empty_filter_immediately_removes_the_invitation_or_replay(
        self, replaying
    ):
        at = _make_apptest().run(timeout=45)
        replay = at.button(key="sample_invitation_replay")
        if replaying:
            replay.click().run(timeout=45)
            assert at.button(key="tour_sp_next")
        at.checkbox(key=editor_key(at, "filter_favorites")).check().run(timeout=45)
        assert not at.exception, at.exception
        body = " ".join(m.value for m in at.markdown)
        assert "No trials match your filters" in body and "Starred trials only" in body
        assert at.session_state["_tutorial_context"]["n_trials"] == 0
        assert not any(
            b.key in {"sample_invitation_replay", "tour_sp_next"} for b in at.button
        )
        at.button(key="clear_all_trial_filters").click().run(timeout=45)
        assert not at.exception, at.exception
        assert at.session_state["_tutorial_context"]["n_trials"] > 0
        assert not at.session_state["single_animate"]

    def test_a_words_only_demo_reading_cannot_start_or_continue_the_replay(
        self, monkeypatch
    ):
        """Mapping the fixations' Participant ID to another column leaves every
        demo reading with words and no fixations. A multi-screen dataset refuses
        a screen that one table lacks, so the demo here is its Paragraph screens
        read as single-screen data, without raw gaze."""
        import pandas as pd

        from scanpath_studio.dataio import data
        from scanpath_studio.dataio.readings import reading_key
        from scanpath_studio.shared.constants import VIEW_CORPUS, VIEW_SCANPATH
        from scanpath_studio.ui import app, data_source
        from tests.conftest import edit_builtin_mapping

        screen_columns = ["part", "screen_index", "combined_screen"]
        paragraphs = tuple(
            frame[frame["part"].eq("Paragraph")].drop(columns=screen_columns)
            for frame in data.load_sample_data()
        )
        monkeypatch.setattr(data_source, "load_sample_data", lambda: paragraphs)
        monkeypatch.setattr(
            app, "normalized_sample_raw_gaze", lambda: (pd.DataFrame(), None, None)
        )

        at = _make_apptest().run(timeout=45)
        selection = at.session_state["_share_selection"]
        original = reading_key(selection["participant_id"], selection["trial_id"])
        edit_builtin_mapping(at, {"col_map_fix_participant": "difficulty_level"})
        pin_view(at, VIEW_SCANPATH)
        at.run(timeout=45)
        picker = at.selectbox(key=editor_key(at, "single_trial_id"))
        replayable = next(
            i
            for i, label in enumerate(picker.options)
            if "[Adv]" in label or "[Ele]" in label
        )
        picker.select_index(replayable).run(timeout=45)
        _replay_tour(at)
        assert at.button(key="tour_sp_next")
        at.selectbox(key=editor_key(at, "single_trial_id")).set_value(original).run(
            timeout=45
        )
        assert not at.exception, at.exception
        assert at.session_state["single_trial_id"] == original
        assert not at.session_state["_tutorial_context"]["selected_has_fixations"]
        assert not any(b.key == "tour_sp_next" for b in at.button)

        for view in (VIEW_SCANPATH, VIEW_CORPUS):
            pin_view(at, view)
            at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.TaskGuides()
            at.run(timeout=45)
            assert not at.exception, at.exception
            assert not any(b.key == "tutorial_start_welcome" for b in at.button)
            selection = at.session_state["_share_selection"]
            assert (
                reading_key(selection["participant_id"], selection["trial_id"])
                == original
            )

    @pytest.mark.parametrize(
        "screen, expected", [(None, False), ("intro", False), ("question", True)]
    )
    def test_the_offscreen_replay_uses_fixations_on_the_selected_screen(
        self, screen, expected
    ):
        from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
        from scanpath_studio.ui import tour

        words, fixations = make_multipart_synthetic_data()
        combos = words[["participant_id", "trial_id"]].drop_duplicates()
        selection = {
            "participant_id": "synthetic",
            "trial_id": "multipart_demo",
            "screen_id": screen,
        }
        with mock.patch.object(
            tour.st, "session_state", {"_share_selection": selection}
        ):
            assert (
                tour.sample_replay_outside_scanpath(
                    words, fixations[fixations["screen_id"].eq("question")], combos
                )
                is expected
            )


class TestSetupWizard:
    """The hybrid setup wizard for the Upload source."""

    @staticmethod
    def _inject(monkeypatch):
        import pandas as pd

        from scanpath_studio.ui import app

        raw_words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2", "p2"],
                "trial_id": ["t1", "t1", "t1", "t1"],
                "word_id": [1, 2, 1, 2],
                "IA_LEFT": [0, 10, 0, 10],
                "IA_RIGHT": [10, 20, 10, 20],
                "IA_TOP": [0, 0, 0, 0],
                "IA_BOTTOM": [10, 10, 10, 10],
                "IA_LABEL": ["a", "b", "a", "b"],
                "difficulty_level": ["Adv", "Adv", "Ele", "Ele"],
                "junk_col": [9, 9, 9, 9],
            }
        )
        raw_fix = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "trial_id": ["t1", "t1", "t1"],
                "CURRENT_FIX_X": [5.0, 15.0, 5.0],
                "CURRENT_FIX_Y": [5.0, 5.0, 5.0],
                "CURRENT_FIX_DURATION": [100, 120, 90],
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                raw_words
                if kw["state_prefix"] == "col_map_words"
                else raw_fix
                if kw["state_prefix"] == "col_map_fix"
                else pd.DataFrame()
            ),
        )
        return app

    def test_add_data_button_enters_wizard(self):
        """Clicking '➕ Add data' from a built-in source opens the upload wizard.
        The handler must run in an on_click callback (Streamlit forbids
        reassigning a widget key inline), and the wizard state rides a plain
        ``_show_upload_wizard`` flag — NOT the data_source_choice radio key, which
        Streamlit garbage-collects while the radio isn't rendered (bouncing the
        user out of the wizard mid-edit, esp. for a composite trial id)."""
        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert any(s.key == "data_source_picker" for s in at.selectbox)
        _enter_add_data(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["_show_upload_wizard"] is True
        assert at.session_state["setup_complete"] is False
        # The wizard owns the page: its Cancel button shows and the dataset
        # picker does not.
        assert any(b.key == "cancel_add_data" for b in at.button)
        assert not any(s.key == "data_source_picker" for s in at.selectbox)

    def test_wizard_active_then_finalize_renders_tabs(self, monkeypatch):
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Wizard is active: the finalize button is shown and tabs are not yet up.
        assert any(b.key == "wizard_finalize" for b in at.button)
        assert "single_trial_id" not in rendered_keys(at, at.selectbox)

        # Finalizing reveals the visualization (collapsed Data & mapping panel +
        # the trial picker), and the kept columns are pruned.
        at.session_state["setup_complete"] = True
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert any(b.key == "wizard_reconfigure" for b in at.button)

    def test_wizard_prunes_unkept_columns(self, monkeypatch):
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Finalize with defaults (keep detected optional fields, drop unclaimed),
        # then confirm the stored frame is actually thinned.
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        words = at.session_state["_datasets"][at.session_state["data_source_choice"]][
            "words"
        ]
        # junk_col is unclaimed and not kept -> pruned; difficulty_level is a
        # detected condition kept by default -> survives.
        assert "junk_col" not in words.columns
        assert "difficulty_level" in words.columns

    def test_add_reads_a_field_changed_with_the_click(self, monkeypatch):
        """A field whose change reaches the app in the same message as the
        click (a select left open, then ✅ Add dataset) is added with it."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        at.selectbox(key=editor_key(at, "col_map_words_text")).set_value(
            "difficulty_level"
        )
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        entry = at.session_state["_datasets"][at.session_state["data_source_choice"]]
        assert entry["schemas"]["words"]["text"] == "difficulty_level"
        assert list(entry["words"]["text"]) == ["Adv", "Adv", "Ele", "Ele"]

    def test_stored_dataset_remap_overwrites_in_place(self, monkeypatch):
        """A stored dataset's Column-mapping section is editable: remapping a
        field to a surviving column re-derives the frames and overwrites the
        entry in place, and the columns dropped at import are recorded for the
        note."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        name = at.session_state["data_source_choice"]
        entry = at.session_state["_datasets"][name]
        # The unmapped/unkept column is recorded as dropped (drives the note).
        assert "junk_col" in entry["dropped_columns"]["words"]
        open_dataset_editor(at)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The editable remap form renders for a stored dataset.
        assert any(b.key == f"remap_apply_{name}" for b in at.button)

        # Remap the word text to a surviving (kept) column and apply.
        text_key = f"remap_{name}_words_text"
        text_box = [s for s in at.selectbox if s.key == editor_key(at, text_key)]
        assert text_box, "word-text remap selectbox not rendered"
        text_box[0].set_value("difficulty_level")
        pin_data_view(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        apply_button = [b for b in at.button if b.key == f"remap_apply_{name}"]
        assert apply_button, "remap Apply button not rendered"
        apply_button[0].click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        # The entry was overwritten in place: new schema + re-derived frame.
        entry = at.session_state["_datasets"][name]
        assert entry["schemas"]["words"]["text"] == "difficulty_level"
        assert list(entry["words"]["text"]) == ["Adv", "Adv", "Ele", "Ele"]

    def test_save_reads_a_field_changed_with_the_click(self, monkeypatch):
        """✅ Save changes keeps a field whose change reaches the app in the
        same message as the click."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        name = at.session_state["data_source_choice"]
        open_dataset_editor(at)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        text_key = editor_key(at, f"remap_{name}_words_text")
        at.selectbox(key=text_key).set_value("difficulty_level")
        next(b for b in at.button if b.key == f"remap_apply_{name}").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        entry = at.session_state["_datasets"][name]
        assert entry["schemas"]["words"]["text"] == "difficulty_level"
        assert list(entry["words"]["text"]) == ["Adv", "Adv", "Ele", "Ele"]

    def test_a_save_request_left_after_the_editor_closed_never_fires(self, monkeypatch):
        """A second click on ✅ Save changes that lands after the first save
        closed the editor leaves nothing that saves the next edit on its own:
        the click records nothing with the editor closed, and a request left
        over is dropped while the editor is off screen."""
        from scanpath_studio.shared.constants import DATASET_EDITOR_OPEN_KEY
        from scanpath_studio.ui import tabs
        from scanpath_studio.ui.dataset_editor import (
            REMAP_SAVE_KEY,
            request_remap_save,
        )

        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        name = at.session_state["data_source_choice"]
        open_dataset_editor(at)
        next(b for b in at.button if b.key == f"remap_apply_{name}").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert DATASET_EDITOR_OPEN_KEY not in at.session_state

        with monkeypatch.context() as patch:
            patch.setattr(tabs.st, "session_state", {})
            request_remap_save(name)
            assert REMAP_SAVE_KEY not in tabs.st.session_state

        at.session_state[REMAP_SAVE_KEY] = name
        pin_data_view(at)
        at.run(timeout=60)
        assert REMAP_SAVE_KEY not in at.session_state
        open_dataset_editor(at)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state[DATASET_EDITOR_OPEN_KEY] is True
        assert any(b.key == f"remap_apply_{name}" for b in at.button)

    def test_saving_a_text_level_aoi_table_keeps_every_trials_boxes(self, monkeypatch):
        """A Words table with no participant column (one row per word per
        *text*) is broadcast onto the readers at import. ✅ Save changes on the
        ✏️ Edit dataset screen — what attaching a metadata table there asks for
        — re-derives it onto the ``""`` placeholder reader, and must broadcast
        it back, or every trial loses its word boxes and its text."""
        import pandas as pd

        from scanpath_studio.dataio.readings import extract_trial
        from scanpath_studio.shared.constants import DATASET_EDITOR_OPEN_KEY
        from scanpath_studio.ui import app

        raw_words = pd.DataFrame(
            {
                "trial_id": ["t1", "t1"],
                "word_id": [1, 2],
                "IA_LEFT": [0, 10],
                "IA_RIGHT": [10, 20],
                "IA_TOP": [0, 0],
                "IA_BOTTOM": [10, 10],
                "IA_LABEL": ["a", "b"],
            }
        )
        raw_fix = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p2"],
                "trial_id": ["t1", "t1", "t1"],
                "CURRENT_FIX_X": [5.0, 15.0, 5.0],
                "CURRENT_FIX_Y": [5.0, 5.0, 5.0],
                "CURRENT_FIX_DURATION": [100, 120, 90],
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                raw_words
                if kw["state_prefix"] == "col_map_words"
                else raw_fix
                if kw["state_prefix"] == "col_map_fix"
                else pd.DataFrame()
            ),
        )

        def boxes_per_trial(entry):
            words, fixations = entry["words"], entry["fixations"]
            pairs = fixations[["participant_id", "trial_id"]].drop_duplicates()
            return {
                (p, t): sorted(extract_trial(words, p, t)["text"])
                for p, t in pairs.itertuples(index=False)
            }

        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        name = at.session_state["data_source_choice"]
        before = boxes_per_trial(at.session_state["_datasets"][name])
        assert before and all(v == ["a", "b"] for v in before.values()), before

        at.session_state[DATASET_EDITOR_OPEN_KEY] = name
        pin_data_view(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        next(b for b in at.button if b.key == f"remap_apply_{name}").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        entry = at.session_state["_datasets"][name]
        assert boxes_per_trial(entry) == before
        assert "_stimulus_words" not in entry["words"].columns

    def test_per_table_trial_pickers_and_setup_step(self, monkeypatch):
        """A Trial ID picker per table (no unified picker and no toggle) and
        the inline Experimental Setup controls both render in the active
        wizard."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # One trial multiselect per present table, and no mode toggle guarding
        # them: naming the column in each table is one pick either way.
        ms_keys = rendered_keys(at, at.multiselect)
        assert "col_map_fix_trial" in ms_keys
        assert "col_map_words_trial" in ms_keys
        assert "col_map_trial_unified" not in ms_keys
        assert not [t for t in at.toggle if "per table" in (t.label or "")]
        # The recording setup starts on the answers that invent
        # nothing — the screen estimated from the data, visual angle off, the
        # text fitted to the word boxes — each one a row of buttons.
        owners = editor_owners(at)
        modes = {owners.get(c.key, c.key): c.value for c in at.segmented_control}
        assert modes[_SETUP_MODE_KEYS["screen"]] == "Estimate from my data"
        assert modes[_SETUP_MODE_KEYS["geometry"]] == (
            "Skip — I don't need visual-angle units"
        )
        assert modes[_SETUP_MODE_KEYS["text"]] == "Scale to the word boxes"

    def test_per_table_trial_toggle_reveals_per_table_pickers(self, monkeypatch):
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state["wizard_trial_per_table"] = True
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        ms_keys = rendered_keys(at, at.multiselect)
        assert "col_map_fix_trial" in ms_keys
        assert "col_map_words_trial" in ms_keys

    def test_finalize_button_stores_named_dataset(self, monkeypatch):
        """Clicking 'Use this dataset' persists the normalized frames
        under a name and switches the data source to it (no re-upload to switch)."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        finalize = [b for b in at.button if b.key == "wizard_finalize"]
        assert finalize, "finalize button not rendered for a valid mapping"
        finalize[0].click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        stored = at.session_state["_datasets"]
        assert stored, "no dataset was stored on finalize"
        name = at.session_state["data_source_choice"]
        assert name in stored
        # The stored entry holds the already-normalized frames, so switching to
        # it later needs no re-upload / re-mapping, and the source switched away
        # from Upload onto the new named dataset.
        assert not stored[name]["fixations"].empty
        assert not stored[name]["words"].empty
        assert name != app.UPLOAD_CHOICE
        assert at.session_state["setup_complete"] is True

    def test_redesigned_wizard_structure(self, monkeypatch):
        """Dataset name at the top, ONE per-table "fields to keep"
        picker directly under that table's own mapping (not a separate
        cross-table stage), and an 'Add dataset' button. difficulty_level (a
        detected meta condition) and junk_col (unclaimed) both live on the
        AOI/words table, so both are offered by its own keep picker."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Dataset name at the top, as long as the dataset table can show.
        assert any(t.key == "wizard_dataset_name" for t in at.text_input)
        name_field = at.text_input(key="wizard_dataset_name")
        assert name_field.proto.max_chars == DATASET_NAME_MAX_CHARS
        ms_keys = rendered_keys(at, at.multiselect)
        # One per-table keep picker, no cross-table Filter/Keep pair.
        assert "wizard_keep_col_map_words" in ms_keys
        assert "col_map_fix_optional" not in ms_keys
        assert "col_map_words_optional" not in ms_keys
        keep_ms = next(
            m
            for m in at.multiselect
            if m.key == editor_key(at, "wizard_keep_col_map_words")
        )
        assert any("difficulty_level" in o for o in keep_ms.options)
        assert any("junk_col" in o for o in keep_ms.options)
        # The chips wrap rather than scroll one row sideways.
        assert keep_ms.proto.wrap is True
        # The fixation extras / noise flag are not mapping selectboxes.
        sel_keys = {s.key for s in at.selectbox if s.key}
        for gone in ("col_map_fix_noise_flag", "col_map_fix_pass_index"):
            assert gone not in sel_keys
        finalize = [b for b in at.button if b.key == "wizard_finalize"]
        assert finalize and "Add dataset" in finalize[0].label

    def test_finalize_selects_new_dataset_in_sidebar(self, monkeypatch):
        """After '➕ Add data' → 'Use this dataset', the new dataset must appear
        in the Data-source picker AND be the selected value.
        The real flow renders the picker first (on a built-in source), so the
        finalize switch must not be lost to the widget's frontend reconciliation."""
        self._inject(monkeypatch)
        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        # Real flow: enter the wizard via the button (picker already rendered).
        _enter_add_data(at)
        at.run(timeout=60)
        # Entering the wizard resets its widgets, so the setup step must be
        # answered *after* that click, not before it.
        answer_setup_step(at)
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        name = at.session_state["data_source_choice"]
        assert name in at.session_state["_datasets"]
        # Flat source selectbox; an uploaded dataset is tagged private
        # ("🔒 <name> (yours)") but its option token (and the value) is the name.
        # The dataset picker is on the Scanpath view; Add dataset leaves the
        # user on the Data page (AppTest remembers it).
        pin_view(at, "Scanpath")
        at.run(timeout=60)
        pickers = [s for s in at.selectbox if s.key == "data_source_picker"]
        assert pickers, "data-source picker not rendered after finalize"
        assert pickers[0].value == name
        assert any(name in o for o in pickers[0].options), (
            name,
            list(pickers[0].options),
        )

    def test_stored_dataset_loads_full_app_without_wizard(self, monkeypatch):
        """Selecting a stored dataset reloads the whole app from the
        persisted frames — no wizard, no re-upload — and renders the trial picker."""
        app = self._inject(monkeypatch)
        # First finalize a dataset to capture its persisted store entry.
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        stored = dict(at.session_state["_datasets"])
        name = at.session_state["data_source_choice"]

        # Fresh session: point straight at the stored dataset (no upload monkeypatch
        # needed — the stored branch never reads uploads).
        at2 = _make_apptest()
        at2.session_state["_datasets"] = stored
        at2.session_state["data_source_choice"] = name
        at2.run(timeout=60)
        assert not at2.exception, f"Streamlit exceptions: {at2.exception}"
        assert not any(b.key == "wizard_finalize" for b in at2.button)
        keys = rendered_keys(at2, [*at2.selectbox, *at2.radio])
        assert any(k.startswith("single") for k in keys), keys

    def test_differing_trial_counts_are_emphasized(self, monkeypatch):
        """When the per-table trial coverage differs the wizard says so
        (an info note when the tables still overlap, not a single green count)."""
        import pandas as pd

        from scanpath_studio.ui import app

        # Words cover t1,t2,t3; fixations only t1,t2 — overlapping but unequal.
        raw_words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1"],
                "trial_id": ["t1", "t2", "t3"],
                "word_id": [1, 1, 1],
                "IA_LEFT": [0, 0, 0],
                "IA_RIGHT": [10, 10, 10],
                "IA_TOP": [0, 0, 0],
                "IA_BOTTOM": [10, 10, 10],
                "IA_LABEL": ["a", "b", "c"],
            }
        )
        raw_fix = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["t1", "t2"],
                "CURRENT_FIX_X": [5.0, 5.0],
                "CURRENT_FIX_Y": [5.0, 5.0],
                "CURRENT_FIX_DURATION": [100, 120],
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                raw_words
                if kw["state_prefix"] == "col_map_words"
                else raw_fix
                if kw["state_prefix"] == "col_map_fix"
                else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The count is a caption under each table's own picker, so
        # differing coverage reads as two different numbers side by side rather
        # than as a sentence about them in a banner.
        captions = [e.value for e in at.caption]
        assert any("3 trials found" in c for c in captions), captions
        assert any("2 trials found" in c for c in captions), captions

    def test_disjoint_trial_ids_warn(self, monkeypatch):
        """When the tables share no trial ids at all (a likely mapping
        error), the wizard warns rather than just noting differing coverage."""
        import pandas as pd

        from scanpath_studio.ui import app

        raw_words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["w1", "w2"],
                "word_id": [1, 1],
                "IA_LEFT": [0, 0],
                "IA_RIGHT": [10, 10],
                "IA_TOP": [0, 0],
                "IA_BOTTOM": [10, 10],
                "IA_LABEL": ["a", "b"],
            }
        )
        raw_fix = pd.DataFrame(
            {
                "participant_id": ["p1", "p1"],
                "trial_id": ["f1", "f2"],
                "CURRENT_FIX_X": [5.0, 5.0],
                "CURRENT_FIX_Y": [5.0, 5.0],
                "CURRENT_FIX_DURATION": [100, 120],
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                raw_words
                if kw["state_prefix"] == "col_map_words"
                else raw_fix
                if kw["state_prefix"] == "col_map_fix"
                else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        warn_text = " ".join(e.value for e in at.warning)
        assert "No trial ids are shared" in warn_text, warn_text

    @staticmethod
    def _text_level_upload(monkeypatch, *, text_ids=("1_1_Ele", "1_2_Adv")):
        """Fixations whose trial id embeds the reader, plus a text-level AOI
        table keyed by `unique_paragraph_id` with no reader."""
        import pandas as pd

        from scanpath_studio.ui import app

        raw_words = pd.DataFrame(
            {
                "unique_paragraph_id": ["1_1_Ele", "1_1_Ele", "1_2_Adv"],
                "IA_ID": [1, 2, 1],
                "IA_LABEL": ["Hello", "world", "Bye"],
                "IA_LEFT": [0, 50, 0],
                "IA_RIGHT": [40, 90, 60],
                "IA_TOP": [0, 0, 0],
                "IA_BOTTOM": [20, 20, 20],
            }
        )
        raw_fix = pd.DataFrame(
            {
                "participant_id": ["l37", "l37", "l42", "l42"],
                "unique_trial_id": [
                    "l37_273_1_1_Ele",
                    "l37_273_1_2_Adv",
                    "l42_1129_1_1_Ele",
                    "l42_1129_1_2_Adv",
                ],
                "unique_paragraph_id": [*text_ids, *text_ids],
                "CURRENT_FIX_X": [5.0, 5.0, 5.0, 5.0],
                "CURRENT_FIX_Y": [5.0, 5.0, 5.0, 5.0],
                "CURRENT_FIX_DURATION": [100, 120, 90, 110],
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                raw_words
                if kw["state_prefix"] == "col_map_words"
                else raw_fix
                if kw["state_prefix"] == "col_map_fix"
                else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The mapping: the fixations keyed by their own per-reader
        # trial id and reader, the Words table by its text alone. (Auto-detection
        # proposes the one column both tables share for both.)
        at.multiselect(key=editor_key(at, "col_map_fix_trial")).set_value(
            ["unique_trial_id"]
        )
        at.multiselect(key=editor_key(at, "col_map_fix_participant")).set_value(
            ["participant_id"]
        )
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        return at

    def test_a_text_level_aoi_table_attaches_by_text_id(self, monkeypatch):
        """The wizard says which join it used, and the per-reader trial ids do
        not read as a mapping error."""
        at = self._text_level_upload(monkeypatch)
        captions = " ".join(e.value for e in at.caption)
        assert "Words attach to trials by Text ID" in captions, captions
        assert "all 4 trials have word boxes" in captions, captions
        warn_text = " ".join(e.value for e in at.warning)
        assert "No trial ids are shared" not in warn_text, warn_text
        assert not [e.value for e in at.error]
        payload = at.session_state["_wizard_finalize_payload"]
        assert len(payload["words"]) == 6  # 3 boxes x 2 readers
        assert set(payload["words"]["trial_id"]) == set(
            payload["fixations"]["trial_id"]
        )

    def test_a_partial_join_is_a_warning_not_the_green_caption(self, monkeypatch):
        """A join worth acting on is never shown as success."""
        at = self._text_level_upload(monkeypatch, text_ids=("1_1_Ele", "nope"))
        warn_text = " ".join(e.value for e in at.warning)
        assert "2 of 4 trials have word boxes" in warn_text, warn_text
        captions = " ".join(e.value for e in at.caption)
        assert "Words attach to trials" not in captions, captions

    def test_an_aoi_table_nothing_joins_blocks_the_add(self, monkeypatch):
        """No shared trial id and no shared Text ID stops the wizard
        with a message, instead of adding a dataset with no AOIs."""
        at = self._text_level_upload(monkeypatch, text_ids=("x", "y"))
        errors = " ".join(e.value for e in at.error)
        assert "Text ID" in errors and "no word boxes" in errors, errors
        assert "_wizard_finalize_payload" not in at.session_state

    def test_raw_gaze_only_incomplete_mapping_blocks_finalize(self, monkeypatch):
        """A raw-gaze-only upload with an unmappable trial id must block
        finalize (raw-gaze problems are folded in) instead of storing an empty
        dataset.

        The button stays **enabled** while incomplete, because a disabled
        control cannot be pressed and the red required-field marking is
        triggered by the attempt. What must hold — and is what this test is
        really about — is that pressing it stores nothing.
        """
        import pandas as pd

        from scanpath_studio.ui import app, mapping_ui

        # No participant/trial/x/y the schema can auto-detect.
        raw_gaze = pd.DataFrame({"foo": [1, 2, 3], "bar": [4, 5, 6]})
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                raw_gaze if kw["state_prefix"] == "col_map_raw_gaze" else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Finalize is shown and pressable; the blocking problem mentions raw gaze.
        finalize = [b for b in at.button if b.key == "wizard_finalize"]
        assert finalize and not finalize[0].disabled
        # Before a click, one quiet line under the button names the blocker;
        # nothing is red yet.
        assert not [e for e in at.error if "Raw gaze" in e.value]
        (needed,) = [c.value for c in at.caption if "Still needed:" in c.value]
        assert "Raw gaze" in needed

        # The guarantee: pressing it stores no dataset, and the wizard stays up.
        finalize[0].click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # ...and pressing it explains itself. This blocker has no required
        # field on screen to turn red, so without this the button is a dead
        # end — press, nothing happens, nothing says why.
        err_text = " ".join(e.value for e in at.error)
        assert "Raw gaze" in err_text, err_text
        # AppTest's session_state is not a dict — no `.get()`.
        stored = (
            at.session_state["_datasets"] if "_datasets" in at.session_state else {}
        )
        assert not stored, stored
        assert at.session_state[mapping_ui.ADD_ATTEMPTED_KEY] is True
        assert [b for b in at.button if b.key == "wizard_finalize"]
        # The red list replaces the quiet line.
        assert not [c for c in at.caption if "Still needed:" in c.value]

    @pytest.mark.parametrize(
        ("uploaded", "expected"),
        [
            pytest.param((), None, id="nothing-uploaded"),
            pytest.param(
                ("col_map_words", "col_map_fix"),
                ["Still needed: Recording setup: Screen"],
                id="mapped-setup-unanswered",
            ),
            pytest.param(
                ("col_map_raw_gaze",),
                ["Raw gaze", " · Recording setup: Screen"],
                id="mapping-and-setup",
            ),
        ],
    )
    def test_still_needed_line_names_every_blocker(
        self, monkeypatch, uploaded, expected
    ):
        """The quiet line under ✅ Add dataset names the mapping problems and
        the unanswered Recording-setup groups, and is absent when nothing is
        uploaded (there is nothing to add yet, not something missing)."""
        import pandas as pd

        from scanpath_studio.ui import app

        sample_words, sample_fix = app.load_sample_data()
        frames = {
            "col_map_words": sample_words,
            "col_map_fix": sample_fix,
            "col_map_raw_gaze": pd.DataFrame({"foo": [1, 2, 3], "bar": [4, 5, 6]}),
        }
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                frames[kw["state_prefix"]]
                if kw["state_prefix"] in uploaded
                else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        # Every setup line starts answered; deselecting one leaves it open.
        at.session_state[_SETUP_MODE_KEYS["screen"]] = None
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        lines = [c.value for c in at.caption if "Still needed:" in c.value]
        if expected is None:
            assert not lines, lines
            return
        (line,) = lines
        for part in expected:
            assert part in line, line

    def test_composite_trial_dataset_restores_picker_on_switch_back(self, monkeypatch):
        """A stored dataset whose trial id is composite must restore
        _composite_trial_columns on reselect, overriding whatever source was
        loaded last. The flag does not change the *picker* (there is one picker
        for every mapping) — it is what lets the trial chips spell the joined id
        back out."""
        import pandas as pd

        from scanpath_studio.ui import app

        # A participant- and a text-level id present → unified default composes
        # them (a composite trial id).
        raw_words = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1"],
                "paragraph_id": ["A", "A", "B"],
                "text_id": ["1", "1", "1"],
                "word_id": [1, 2, 1],
                "IA_LEFT": [0, 10, 0],
                "IA_RIGHT": [10, 20, 10],
                "IA_TOP": [0, 0, 0],
                "IA_BOTTOM": [10, 10, 10],
                "IA_LABEL": ["a", "b", "a"],
            }
        )
        raw_fix = pd.DataFrame(
            {
                "participant_id": ["p1", "p1", "p1"],
                "paragraph_id": ["A", "A", "B"],
                "text_id": ["1", "1", "1"],
                "CURRENT_FIX_X": [5.0, 15.0, 5.0],
                "CURRENT_FIX_Y": [5.0, 5.0, 5.0],
                "CURRENT_FIX_DURATION": [100, 120, 90],
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                raw_words
                if kw["state_prefix"] == "col_map_words"
                else raw_fix
                if kw["state_prefix"] == "col_map_fix"
                else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert set(at.session_state["_composite_trial_columns"]) == {
            "participant_id",
            "paragraph_id",
        }
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        stored = dict(at.session_state["_datasets"])
        name = at.session_state["data_source_choice"]
        assert set(stored[name]["composite_trial_columns"]) == {
            "participant_id",
            "paragraph_id",
        }

        # Fresh session with STALE composite state (as if Demo was loaded last).
        at2 = _make_apptest()
        at2.session_state["_datasets"] = stored
        at2.session_state["data_source_choice"] = name
        at2.session_state["_composite_trial_columns"] = None
        at2.run(timeout=60)
        assert not at2.exception, f"Streamlit exceptions: {at2.exception}"
        assert set(at2.session_state["_composite_trial_columns"]) == {
            "participant_id",
            "paragraph_id",
        }
        keys = rendered_keys(at2, at2.selectbox)
        assert "single_trial_id" in keys, keys
        assert not any(k.startswith("single_composite_") for k in keys), keys

    def test_recording_setup_writes_shared_global_key(self, monkeypatch):
        """The Recording-setup step feeds the shared ``global_*`` keys
        the rest of the app reads — the answers the user chose, at once. The
        screen's own starting answer (the estimate) waits for Add dataset, so
        leaving the screen hands the previous dataset nothing."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state["global_canvas_width"] = 1234
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # On the estimate there is nothing to type, and nothing is written.
        assert "wizard_setup_screen_w" not in rendered_keys(at, at.number_input)
        assert at.session_state["global_canvas_width"] == 1234

        at.session_state[_SETUP_MODE_KEYS["screen"]] = _SCREEN_KNOW
        at.run(timeout=60)
        width = [
            n
            for n in at.number_input
            if n.key == editor_key(at, "wizard_setup_screen_w")
        ]
        assert width, "'I know the resolution' did not reveal the width input"
        width[0].set_value(1999)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["global_canvas_width"] == 1999


@pytest.mark.timeout(120)
class TestCorpusAnalysisTab:
    """The 'Corpus Analysis' view hosts the question-oriented analysis sections
    (Per text / Per participant / Groups)."""

    @pytest.mark.parametrize(
        ("subtab", "view_key"),
        [
            ("Overview", "corpus_measure"),
            ("Per text", "ptext_view"),
            ("Per participant", "prdr_view"),
            ("Groups", "cmp_view"),
        ],
    )
    def test_analysis_sections_render(self, subtab, view_key):
        # Demo source: several participants / trials / texts, so every section
        # has data. The subtabs are lazy — only the open one runs — so each
        # section is opened by name through the keyed tab bar.
        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        at.session_state["corpus_subtab"] = subtab
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.error == [], f"st.error calls: {[e.value for e in at.error]}"
        owners = editor_owners(at)
        keys = {owners.get(s.key, s.key) for s in at.selectbox}
        assert view_key in keys, f"{view_key} view selector not found"
        # The Screen picker is offered only by a multipart corpus, and only
        # in Per text. The demo keeps every screen of each reading.
        assert ("ptext_screen" in keys) == (subtab == "Per text")

    def test_per_text_opens_on_the_scanpath_trials_text(self):
        """Per text opens on the text of the trial the user has open in
        Scanpath, not on the first text."""
        from scanpath_studio import api

        words = api.load_sample_data(names="canonical").words
        trial_col = "unique_trial_id" if "unique_trial_id" in words else "trial_id"
        # The last text in the pool, so it is never the picker's default.
        text_col = next(
            c
            for c in ("unique_text_id", "text_id", "unique_paragraph_id")
            if c in words
        )
        last = max(words[text_col].astype(str).unique())
        trial = str(words.loc[words[text_col].astype(str) == last, trial_col].iloc[0])

        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        at.session_state["corpus_subtab"] = "Per text"
        at.session_state["single_trial_id"] = trial
        at.run(timeout=60)
        assert not at.exception, at.exception
        picked = at.selectbox(key=editor_key(at, "ptext_text")).value
        assert picked.startswith(f"{last} "), picked

    def test_data_without_ia_columns_says_it_has_no_measures(self):
        """The page computes no reading measure, so boxes + fixations alone (the synthetic trial, a Tobii/SMI
        upload) get the page's "no reading measures" notice, not derived ones."""
        at = _make_apptest(synthetic=True)
        pin_view(at, "Corpus Analysis")
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert any("No reading measures" in i.value for i in at.info)
        assert "ptext_measure" not in rendered_keys(at, at.selectbox)

    def test_only_the_open_subtab_runs(self, monkeypatch):
        """Only the open subtab runs: the hidden Per sentence table must not
        run on every Corpus rerun."""
        from scanpath_studio.ui import corpus_tab

        calls = []
        real = corpus_tab._render_per_sentence_tab
        monkeypatch.setitem(
            corpus_tab._SECTION_VIEWS,
            CorpusSection.PER_SENTENCE,
            lambda *a, **k: calls.append(1) or real(*a, **k),
        )
        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert calls == [], "Per sentence ran while Per text was open"
        # A fresh app per tab: AppTest's router does not follow the app's own
        # `st.switch_page`, so a second run would land back on Scanpath.
        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        at.session_state["corpus_subtab"] = "Per sentence"
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert calls, "Per sentence never ran once opened"
        assert "sentence_measure" in rendered_keys(at, at.selectbox)

    @pytest.mark.parametrize(
        ("view_key", "view"),
        [
            ("ptext_view", "Word × participant heatmap"),
            ("ptext_view", "Cohort profile"),
            ("ptext_view", "Measure on the stimulus"),
            ("ptext_view", "Measure vs feature"),
            ("ptext_view", "Skip / regression rate"),
            ("prdr_view", "Reading summary"),
            ("prdr_view", "Progressive vs regressive"),
            ("prdr_view", "Landing-position curve"),
            ("prdr_view", "Per-trial trend"),
            ("pgrp_view", "Word profile"),
            ("pgrp_view", "Participant summary table"),
            ("cmp_view", "Difference word profile"),
            ("cmp_view", "Side-by-side summary bars"),
            ("cmp_view", "Group means & difference"),
            ("cmp_view", "Two-group word heatmap"),
        ],
    )
    def test_each_analysis_view_renders(self, view_key, view):
        # Drive each non-default analysis view and confirm it renders cleanly.
        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        # The two-group comparison views live behind the Groups 'Compare a second
        # group' toggle; the single-group views show with it off.
        at.session_state["groups_compare"] = view_key == "cmp_view"
        at.session_state["corpus_subtab"] = {
            "ptext_view": "Per text",
            "prdr_view": "Per participant",
        }.get(view_key, "Groups")
        at.session_state[view_key] = view
        at.run(timeout=60)
        assert not at.exception, f"{view_key}={view!r}: {at.exception}"
        assert at.error == [], (
            f"{view_key}={view!r} st.error: {[e.value for e in at.error]}"
        )

    def test_reading_speed_without_timestamps_is_labelled_an_estimate(self):
        """With no onset column the fixations are numbered 0, 1, 2, …; the
        Reading summary's speed is then a duration estimate and says so, and
        the over-time view offers no `timestamp_ms` axis."""
        import pandas as pd

        from scanpath_studio import api
        from scanpath_studio.dataio.data import load_sample_data
        from tests.conftest import demo_text_slice

        # A new dataset misses every cache: two readings keep each view's
        # first run small.
        raw_words, raw_fix = demo_text_slice(*load_sample_data())
        fixation_schema = api.propose_schema(raw_fix, "fixations") | {"timestamp": None}
        words, fixations = api.load_scanpath_data(
            raw_words, raw_fix, fixation_schema=fixation_schema, names="canonical"
        )

        def opened(view, **state):
            # A fresh app per view: AppTest's router does not follow the
            # app's own `st.switch_page` on a second run.
            at = AppTest.from_file(APP_SCRIPT)
            at.session_state["_datasets"] = {
                "No clock": {
                    "words": words,
                    "fixations": fixations,
                    "raw_gaze": pd.DataFrame(),
                    "filter_fields": [],
                    "composite_trial_columns": [],
                }
            }
            at.session_state["data_source_choice"] = "No clock"
            pin_view(at, "Corpus Analysis")
            at.session_state["corpus_subtab"] = "Per participant"
            at.session_state["prdr_view"] = view
            for key, value in state.items():
                at.session_state[key] = value
            at.run(timeout=120)
            assert not at.exception, f"Streamlit exceptions: {at.exception}"
            return at

        at = opened("Reading summary")
        assert "Reading speed (estimate)" in [m.label for m in at.metric]
        assert any("no fixation timestamps" in c.value for c in at.caption)

        at = opened("Fixation duration over time", prdr_measure="Fixation duration")
        x_axis = [s for s in at.selectbox if s.label == "X axis"]
        # Only the fixation order is offered; no `timestamp_ms` axis.
        assert x_axis and len(x_axis[0].options) == 1
        assert "order" in x_axis[0].options[0].lower()

    def test_group_means_view_is_descriptive_and_names_shared_readers(self):
        """The Groups summary runs no significance test, and when the same
        readers are in both groups (the demo's default Difficulty split) it
        says so and withholds the standardized difference."""
        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        at.session_state["corpus_subtab"] = "Groups"
        at.session_state["groups_compare"] = True
        at.session_state["cmp_view"] = "Group means & difference"
        at.run(timeout=60)
        assert not at.exception, at.exception
        assert "cmp21_test" not in rendered_keys(at, at.selectbox)
        captions = " ".join(c.value for c in at.caption)
        assert "in both" in captions
        assert "standardized difference is not shown" in captions
        text = " ".join(m.value for m in at.markdown) + captions
        assert "p =" not in text and "Mann" not in text and "Welch" not in text
        d = next(m for m in at.metric if m.label == "Standardized difference")
        assert d.value == "—"
        # Laid out like Texts and Participants: the same "Reading measure"
        # picker, a true minus sign, and their dot-and-range chart, one row
        # per group.
        picker = at.selectbox(key=editor_key(at, "cmp_measure"))
        assert picker.label == "Reading measure"
        diff = next(m for m in at.metric if m.label == "Difference (A − B)")
        assert "-" not in diff.value, diff.value
        from scanpath_studio.ui.corpus_tab import _fmt_stat

        assert _fmt_stat(-10.75) == "\N{MINUS SIGN}10.75"
        charts = [json.loads(c.proto.spec) for c in at.get("plotly_chart")]
        rows = [
            trace["y"]
            for chart in charts
            for trace in chart["data"]
            if trace.get("error_x")
        ]
        assert [len(r) for r in rows] == [2], rows

    def test_the_measure_and_error_bars_are_explained_in_place(self):
        """The Measure picker carries the register's definition, unit and
        what one plotted value is; the error-bar choice says what it shows."""
        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        at.session_state["corpus_subtab"] = "Per text"
        at.session_state["ptext_view"] = "Cohort profile"
        at.session_state["ptext3_spread"] = "SEM"
        at.run(timeout=60)
        assert not at.exception, at.exception
        captions = [c.value for c in at.caption]
        note = at.selectbox(key=editor_key(at, "ptext_measure")).proto.help
        assert "All time spent on a word" in note and "Unit: ms." in note
        (chart,) = at.get("plotly_chart")
        layout = json.loads(chart.proto.spec)["layout"]
        assert "Mean across participants, SEM band" in layout["title"]["text"]
        assert "Title · 8 words" in layout["title"]["text"]
        assert not any("words on this screen" in c for c in captions)
        assert layout["yaxis"]["title"]["text"] in chart.proto.alt
        assert not any("Each word's value is the mean" in c for c in captions)
        assert any(
            c.startswith("SEM: how precisely the center is known") for c in captions
        )

    def test_group_filter_set_mode_renders(self):
        # The 'Independent filter sets' group-definition mode must render for
        # both the single-group
        # (compare off) and two-group (compare on) cases of the Groups tab.
        single = _make_apptest()
        pin_view(single, "Corpus Analysis")
        single.session_state["corpus_subtab"] = "Groups"
        single.session_state["groups_compare"] = False
        single.session_state["pgrp_mode"] = "Independent filter sets"
        single.run(timeout=60)
        assert not single.exception, f"Streamlit exceptions: {single.exception}"
        assert single.error == [], f"st.error: {[e.value for e in single.error]}"

        compare = _make_apptest()
        pin_view(compare, "Corpus Analysis")
        compare.session_state["corpus_subtab"] = "Groups"
        compare.session_state["groups_compare"] = True
        compare.session_state["cmp_mode"] = "Independent filter sets"
        compare.run(timeout=60)
        assert not compare.exception, f"Streamlit exceptions: {compare.exception}"
        assert compare.error == [], f"st.error: {[e.value for e in compare.error]}"


@pytest.mark.timeout(90)
class TestShareLinkCurrent:
    """The merged Share action always receives the current view."""

    def test_link_tracks_settings_without_a_second_refresh_button(self):
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert "_share_query_current" in at.session_state
        q1, _ = at.session_state["_share_query_current"]
        current = (
            at.session_state["global_show_word_boxes"]
            if "global_show_word_boxes" in at.session_state
            else True
        )
        at.session_state["global_show_word_boxes"] = not current
        at.run(timeout=30)
        q2, _ = at.session_state["_share_query_current"]
        assert q2 != q1, "Refresh & Copy must receive the current settings"
        assert not [button for button in at.button if button.key == "share_refresh"]
        assert not at.exception, f"Streamlit exceptions: {at.exception}"


@pytest.mark.timeout(120)
class TestNavRegressions:
    """Guards for the top nav and the trial-selection controls."""

    def test_participant_filter_applies_same_run(self):
        # The Filter-trials controls live in the Scanpath view; changing one
        # must narrow the trial pool on the SAME rerun, not one rerun late from
        # the previous run's stash.
        at = _make_apptest()  # bundled 2-reader demo
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        picker = [s for s in at.selectbox if s.key == editor_key(at, "single_trial_id")]
        assert picker, "trial picker (single_trial_id) not found"
        n_before = len(picker[0].options)
        fp = [
            m for m in at.multiselect if m.key == editor_key(at, "filter_participants")
        ]
        assert fp, "participant filter not found"
        assert len(fp[0].options) > 1
        # Interact (fires on_change) — not a bare session_state set.
        fp[0].set_value([fp[0].options[0]]).run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        picker2 = [
            s for s in at.selectbox if s.key == editor_key(at, "single_trial_id")
        ]
        assert picker2, "trial picker missing after filtering"
        n_after = len(picker2[0].options)
        assert n_after < n_before, (
            f"participant filter did not apply on the same run: {n_before} -> {n_after}"
        )

    def test_share_offers_link_code_and_file(self):
        """🔗 Share is one switch — Link · Code · File — and File holds the
        settings file."""
        from scanpath_studio.ui.url_state import SHARE_LINK, SHARE_SECTION_KEY

        at = _make_apptest(synthetic=True)
        at.session_state[SUBTAB_KEY] = SUBTAB_SHARE
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        switch = [
            c
            for c in at.segmented_control
            if c.key == editor_key(at, SHARE_SECTION_KEY)
        ]
        assert switch, "the Link · Code · File switch is missing"
        assert list(switch[0].options) == [
            "Link · open this view",
            "Code · recreate or open it",
            "Settings file · restore settings",
        ]
        assert switch[0].value == SHARE_LINK
        # Link is the default, and only the chosen part draws.
        assert "_share_query_current" in at.session_state
        assert not [u for u in at.file_uploader if u.key == "plot_config_upload"]

        at.session_state[SUBTAB_KEY] = SUBTAB_SHARE
        at.session_state[SHARE_SECTION_KEY] = "Settings file"
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert [d for d in at.download_button if d.key == "plot_config_download"], (
            "Share → File has no settings download"
        )
        assert [u for u in at.file_uploader if u.key == "plot_config_upload"]
        # The settings can be read here without downloading the file.
        previews = [json.loads(c.value) for c in at.code if c.language == "json"]
        assert len(previews) == 1
        assert previews[0]["settings"]["show_fixations"] is True
        assert previews[0]["selection"]["trial_id"]
        # What the file holds, and what it does not, beside it.
        captions = " ".join(str(c.value) for c in at.caption)
        assert "Includes the figure settings, recording setup and trial" in captions
        assert "Leaves out trial filters, cohort definitions, annotations" in captions


@pytest.mark.timeout(60)
class TestGenericFilenamePowers:
    """Generic wizard powers: regex filename → columns and the character-AOI
    aggregation toggle."""

    def test_regex_derive_exposes_columns_and_aggregate_toggle(self, monkeypatch):
        import pandas as pd

        from scanpath_studio.ui import app

        # A char-level words table + fixations, both keyed only by filename.
        words = pd.DataFrame(
            {
                "word_idx": [0, 0],
                "word": ["AA", "AA"],
                "top_left_x": [80, 100],
                "top_left_y": [50, 50],
                "width": [20, 20],
                "height": [30, 30],
                "page": ["page_1", "page_1"],
                "source_file": ["lit_demo_aoi", "lit_demo_aoi"],
            }
        )
        fix = pd.DataFrame(
            {
                "onset": [1, 2],
                "duration": [10, 10],
                "location_x": [1.0, 2.0],
                "location_y": [1.0, 1.0],
                "page": ["page_1", "page_1"],
                "source_file": ["p1_t1_scan", "p1_t1_scan"],
            }
        )
        frames = {"col_map_words": words, "col_map_fix": fix}
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: frames.get(kw["state_prefix"], pd.DataFrame()),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state["_show_upload_wizard"] = True
        at.session_state["setup_complete"] = False
        # Enable filename derivation in regex mode.
        at.session_state["wizard_filename_split"] = True
        at.session_state["wizard_filename_mode"] = "Extract with a regex"
        at.session_state["wizard_filename_regex"] = (
            r"(?P<pid>p\d+)_(?P<trial>t\d+)_scan"
        )
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Nothing is derived — or offered to map below — until Apply.
        apply_btn = [b for b in at.button if b.key == "wizard_filename_apply"]
        assert apply_btn, "Apply button not rendered"
        apply_btn[0].click().run(timeout=60)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The regex-extracted columns are offered to map as ids…
        trial_pick = [
            m for m in at.multiselect if m.key == editor_key(at, "col_map_fix_trial")
        ]
        assert trial_pick, "trial id multiselect not rendered"
        assert "trial" in trial_pick[0].options
        # …and the character-AOI aggregation toggle renders for the words table.
        assert "wizard_aggregate_char_boxes" in {t.key for t in at.toggle}

    def test_the_filename_derive_control_sits_above_the_table_rows(self, monkeypatch):
        """The *Derive columns from the filename* control comes first in the
        upload part — reserved before the Fixations/AOI rows, filled in once
        their uploads have run."""
        import pandas as pd

        from scanpath_studio.ui import app

        fix = pd.DataFrame(
            {
                "onset": [1, 2],
                "duration": [10, 10],
                "location_x": [1.0, 2.0],
                "location_y": [1.0, 1.0],
                "source_file": ["p1_t1_scan", "p1_t1_scan"],
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: fix if kw["state_prefix"] == "col_map_fix" else pd.DataFrame(),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state["_show_upload_wizard"] = True
        at.session_state["setup_complete"] = False
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        def keys_in_screen_order(node):
            key = getattr(node, "key", None)
            if key:
                yield key
            children = getattr(node, "children", None) or {}
            for index in sorted(children):
                yield from keys_in_screen_order(children[index])

        keys = list(keys_in_screen_order(at.main))
        fixation_rows = [
            i for i, key in enumerate(keys) if key.startswith("col_map_fix_")
        ]
        assert fixation_rows, "the Fixations row rendered no field pickers"
        assert keys.index(editor_key(at, "wizard_filename_split")) < fixation_rows[0]

    def test_raw_gaze_columns_can_be_derived_from_its_filename(self, monkeypatch):
        """The derive step runs once every upload has, raw gaze included, so its
        Table picker offers Raw gaze — and Share → Code still tells the file's
        own columns from the ones made from its name."""
        import pandas as pd

        from scanpath_studio.ui import app

        gaze = pd.DataFrame(
            {
                "gx": [100.0, 110.0, 120.0],
                "gy": [50.0, 50.0, 51.0],
                "time": [0, 2, 4],
                "source_file": ["p1_t1_gaze"] * 3,
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                gaze if kw["state_prefix"] == "col_map_raw_gaze" else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state["_show_upload_wizard"] = True
        at.session_state["setup_complete"] = False
        at.session_state["wizard_dataset_name"] = "Gaze only"
        at.session_state["wizard_filename_split"] = True
        at.session_state["wizard_filename_mode"] = "Extract with a regex"
        at.session_state["wizard_filename_regex"] = (
            r"(?P<reader>p\d+)_(?P<item>t\d+)_gaze"
        )
        at.session_state[_SETUP_MODE_KEYS["screen"]] = "Estimate from my data"
        at.session_state[_SETUP_MODE_KEYS["geometry"]] = (
            "Skip — I don't need visual-angle units"
        )
        at.session_state[_SETUP_MODE_KEYS["text"]] = "Use a default (16 px)"
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        table = next(
            s for s in at.selectbox if s.key == editor_key(at, "wizard_filename_table")
        )
        assert table.options == ["Raw gaze"]
        next(b for b in at.button if b.key == "wizard_filename_apply").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        trial = next(
            m
            for m in at.multiselect
            if m.key == editor_key(at, "col_map_raw_gaze_trial")
        )
        assert "item" in trial.options
        trial.set_value(["item"])
        at.selectbox(key=editor_key(at, "col_map_raw_gaze_participant")).set_value(
            "reader"
        )
        at.selectbox(key=editor_key(at, "col_map_raw_gaze_x")).set_value("gx")
        at.selectbox(key=editor_key(at, "col_map_raw_gaze_y")).set_value("gy")
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        entry = at.session_state["_datasets"]["Gaze only"]
        assert entry["raw_gaze"]["trial_id"].astype(str).unique().tolist() == ["t1"]
        # Made from the file name, so a script reading the file has to be told.
        assert entry["source_recipe"]["derived"] == ["item", "reader"]

    def test_a_filename_derivation_is_made_once_not_on_every_rerun(self, monkeypatch):
        """The add screen reruns on every click; deriving columns from a
        multi-million-row raw-gaze table again each time is what made it slow.
        The derived table is reused until the table or the settings change."""
        import pandas as pd

        from scanpath_studio.dataio import source_tables
        from scanpath_studio.ui import app

        gaze = pd.DataFrame(
            {
                "gx": [100.0, 110.0, 120.0],
                "gy": [50.0, 50.0, 51.0],
                "time": [0, 2, 4],
                "source_file": ["p1_t1_gaze"] * 3,
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                gaze if kw["state_prefix"] == "col_map_raw_gaze" else pd.DataFrame()
            ),
        )
        calls = []
        real = source_tables.extract_columns_from_source_file

        def counting(*args, **kwargs):
            calls.append(kwargs.get("column"))
            return real(*args, **kwargs)

        monkeypatch.setattr(source_tables, "extract_columns_from_source_file", counting)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state["_show_upload_wizard"] = True
        at.session_state["setup_complete"] = False
        at.session_state["wizard_filename_split"] = True
        at.session_state["wizard_filename_mode"] = "Extract with a regex"
        at.session_state["wizard_filename_regex"] = (
            r"(?P<reader>p\d+)_(?P<item>t\d+)_gaze"
        )
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_filename_apply").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert len(calls) == 1
        at.run(timeout=60)
        at.run(timeout=60)
        assert len(calls) == 1, "a rerun derived the columns again"
        trial = next(
            m
            for m in at.multiselect
            if m.key == editor_key(at, "col_map_raw_gaze_trial")
        )
        assert "item" in trial.options
        # New settings derive afresh.
        at.session_state["wizard_filename_regex"] = r"(?P<reader>p\d+)_.*"
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_filename_apply").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert len(calls) == 2

    def test_aggregate_toggle_finalizes_word_boxes(self, monkeypatch):
        # End-to-end: a char-level words upload + the aggregate toggle → the
        # stored dataset holds one box per word (4 char rows → 2 word boxes).
        import pandas as pd

        from scanpath_studio.ui import app

        words = pd.DataFrame(
            {
                "trial_id": ["t"] * 4,
                "word_idx": [0, 0, 1, 1],
                "word": ["AA", "AA", "BB", "BB"],
                "top_left_x": [80, 100, 140, 160],
                "top_left_y": [50] * 4,
                "width": [20] * 4,
                "height": [30] * 4,
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                words if kw["state_prefix"] == "col_map_words" else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.session_state["_show_upload_wizard"] = True
        at.session_state["setup_complete"] = False
        at.session_state["wizard_aggregate_char_boxes"] = True
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        finalize = [b for b in at.button if b.key == "wizard_finalize"]
        assert finalize, "Add dataset button missing (mapping incomplete?)"
        finalize[0].click().run()

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert "_datasets" in at.session_state and at.session_state["_datasets"]
        stored = next(iter(at.session_state["_datasets"].values()))
        assert len(stored["words"]) == 2  # aggregated from 4 char rows

    def test_aggregate_toggle_exposes_block_field_and_keeps_blocks_apart(
        self, monkeypatch
    ):
        # A "block" column (e.g. a question's stem/target answer
        # blocks) each restarting word_idx at 0 must not collapse into one
        # box per shared word_idx once the "AOI block" field is mapped.
        import pandas as pd

        from scanpath_studio.ui import app

        words = pd.DataFrame(
            {
                "trial_id": ["t"] * 8,
                "block": ["stem"] * 4 + ["target"] * 4,
                "word_idx": [0, 0, 1, 1] * 2,
                "word": ["AA", "AA", "BB", "BB", "CC", "CC", "DD", "DD"],
                "top_left_x": [80, 100, 140, 160] * 2,
                "top_left_y": [50] * 4 + [150] * 4,
                "width": [20] * 8,
                "height": [30] * 8,
            }
        )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: (
                words if kw["state_prefix"] == "col_map_words" else pd.DataFrame()
            ),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.session_state["_show_upload_wizard"] = True
        at.session_state["setup_complete"] = False
        at.session_state["wizard_aggregate_char_boxes"] = True
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The block field renders only while the aggregate toggle is on.
        block_pick = [
            s for s in at.selectbox if s.key == editor_key(at, "col_map_words_block")
        ]
        assert block_pick, "AOI block field not rendered"
        block_pick[0].select("block").run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        finalize = [b for b in at.button if b.key == "wizard_finalize"]
        assert finalize, "Add dataset button missing (mapping incomplete?)"
        finalize[0].click().run()

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert "_datasets" in at.session_state and at.session_state["_datasets"]
        stored = next(iter(at.session_state["_datasets"].values()))
        # 4 distinct boxes survive (not 2 merged across blocks).
        assert len(stored["words"]) == 4

    @pytest.mark.parametrize("with_fixations", [False, True])
    def test_merging_characters_with_blank_blocks_keeps_the_words(
        self, monkeypatch, with_fixations
    ):
        import numpy as np
        import pandas as pd

        from scanpath_studio.ui import app

        frames = {
            "col_map_words": pd.DataFrame(
                {
                    "trial_id": ["t"] * 4,
                    "block": [np.nan] * 4,
                    "word_idx": [101, 101, 202, 202],
                    "word": ["AA", "AA", "BB", "BB"],
                    "top_left_x": [80, 100, 140, 160],
                    "top_left_y": [50] * 4,
                    "width": [20] * 4,
                    "height": [30] * 4,
                }
            )
        }
        if with_fixations:
            frames["col_map_fix"] = pd.DataFrame(
                {
                    "trial_id": ["t"] * 3,
                    "word_idx": [101, 202, 202],
                    "x": [90.0, 150.0, 155.0],
                    "y": [60.0] * 3,
                    "duration": [200, 220, 180],
                }
            )
        monkeypatch.setattr(
            uploads,
            "read_uploaded_frame",
            lambda **kw: frames.get(kw["state_prefix"], pd.DataFrame()),
        )
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.session_state["_show_upload_wizard"] = True
        at.session_state["setup_complete"] = False
        at.session_state["wizard_aggregate_char_boxes"] = True
        at.run(timeout=60)
        block_pick = next(
            s for s in at.selectbox if s.key == editor_key(at, "col_map_words_block")
        )
        block_pick.select("block").run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        finalize = next(b for b in at.button if b.key == "wizard_finalize")
        assert not finalize.disabled
        assert finalize.help == "Store this dataset and switch to it."
        payload = at.session_state["_wizard_finalize_payload"]
        words = payload["words"]
        assert words["word_id"].tolist() == [101, 202]
        if with_fixations:
            assert payload["fixations"]["word_id"].tolist() == [101, 202, 202]
        assert words["text"].tolist() == ["AA", "BB"]
        assert words["x"].tolist() == [80, 140]
        assert words["width"].tolist() == [40, 40]
        assert len(payload["fixations"]) == (3 if with_fixations else 0)
        assert payload["schemas"]["words"]["block"] == "block"


@pytest.mark.timeout(120)
class TestFigureAndCanvasSubGroups:
    """Figure, axes and layer settings render together with their stored values.

    Every conditional body in the group (the title/caption pattern boxes, the
    manual grid interval, the colour-bar styling, the custom background picker)
    sits inside a sub-group. Streamlit raises on a container it won't nest, so
    booting with all four bodies open catches a bad nesting; the key assertions
    pin that no setting is dropped.
    """

    def test_every_sub_group_body_renders_with_its_settings_intact(self):
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        # Open the four conditional bodies at once.
        at.session_state["plot_menu_labels"] = True
        at.session_state["plot_menu_grid"] = True
        at.session_state["global_show_title"] = True
        at.session_state["global_title_pattern"] = "{participant_id}"
        at.session_state["global_show_coordinate_grid"] = True
        at.session_state["global_coordinate_grid_auto"] = False
        at.session_state["global_show_fixation_colorbar"] = True
        at.session_state["global_bg_choice"] = "Custom…"
        at.run(timeout=30)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Widgets from every sub-group: 🖥️ Screen, 🔤 Text, 📊 Axes, 🏷️ Labels.
        keys = {w.key for w in at.number_input} | {w.key for w in at.selectbox}
        # The monitor's size is the Data page's (not drawn in the rail).
        assert "global_canvas_width" not in keys
        assert {
            editor_key(at, "global_bg_choice"),
            editor_key(at, "global_x_field"),
        } <= keys
        assert any(
            w.label == "Distance between grid lines (px)" for w in at.number_input
        )
        assert any(w.label == "When to show the label" for w in at.selectbox)
        assert at.session_state["global_title_pattern"] == "{participant_id}"
        assert at.session_state["global_fixation_colorbar_orientation"] in (
            "Vertical",
            "Horizontal",
        )

    def test_axes_and_figure_put_each_setting_in_its_own_panel(self):
        at = _make_apptest(synthetic=True)
        at.session_state["plot_menu_stim"] = True
        at.session_state["plot_menu_labels"] = True
        at.session_state["plot_menu_grid"] = True
        at.session_state["plot_menu_axis_text"] = True
        at.run(timeout=30)
        assert not at.exception
        editor = next(
            bar for bar in at.get("tab_container") if bar.key == "plot_editor_tabs"
        )
        layers, axes, figure = editor.tabs
        assert [tab.label for tab in editor.tabs] == ["Layers", "Axes", "Figure"]
        assert axes.selectbox(key=editor_key(at, "global_x_field")).value == "x"
        assert axes.selectbox(key=editor_key(at, "global_y_field")).value == "y"
        axis_text, grid = axes.get("popover")
        assert grid.proto.popover.label == "Coordinate grid"
        assert axis_text.proto.popover.label == "Titles and ticks"
        assert any(w.label == "Tick step" for w in axis_text.number_input)
        assert any(w.label == "Show coordinate grid" for w in grid.checkbox)
        menus = {menu.proto.popover.label: menu for menu in figure.get("popover")}
        assert list(menus) == [
            "Screen & framing",
            "Title & labels",
            "Hover fields",
            "Legends",
        ]
        assert menus["Screen & framing"].checkbox(key="_rail_crop_to_data") is not None
        assert any(w.label == "Show title" for w in menus["Title & labels"].checkbox)
        assert layers.checkbox(key=editor_key(at, "global_show_text")) is not None

    def test_text_can_be_switched_off_without_crashing_the_figure_controls(self):
        """Typography controls have a host even when the text is hidden."""
        at = _make_apptest(synthetic=True)
        at.session_state["global_show_text"] = False
        at.run(timeout=30)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["global_show_text"] is False


def _dialog_protos(at: AppTest) -> list:
    """The block protos of every dialog the last run drew."""
    found = []

    def walk(node) -> None:
        proto = getattr(node, "proto", None)
        if (
            getattr(getattr(proto, "DESCRIPTOR", None), "name", None) == "Block"
            and proto.WhichOneof("type") == "dialog"
        ):
            found.append(proto)
        for child in getattr(node, "children", {}).values():
            walk(child)

    walk(at._tree)
    return found


def _open_dialog_titles(at: AppTest) -> list[str]:
    return [proto.dialog.title for proto in _dialog_protos(at)]


def _dismiss_dialog(at: AppTest, title: str) -> AppTest:
    """Close the dialog called ``title`` the way ✕, Esc or a click outside does.

    AppTest has no gesture for it, so this sends what the browser sends: a
    trigger on the dialog's own widget id, which only a dialog with an
    ``on_dismiss`` hook has. The run it starts is the app rerun that follows.
    """
    (proto,) = [p for p in _dialog_protos(at) if p.dialog.title == title]
    assert proto.dialog.id, f"{title!r} has no on_dismiss hook, so ✕ / Esc run nothing"
    states = at._tree.get_widget_states()
    trigger = states.widgets.add()
    trigger.id = proto.dialog.id
    trigger.trigger_value = True
    return at._run(widget_state=states)


@pytest.mark.timeout(120)
class TestResetSettings:
    """The rail's Reset settings action puts the visualization back."""

    def test_reset_visualization_restores_defaults(self):
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        # Tweak two viz settings away from their defaults (one layer toggle, one
        # value control), then reset.
        at.session_state["global_show_word_boxes"] = True
        at.session_state["global_saccade_width"] = 7.5
        at.run(timeout=30)
        assert at.session_state["global_show_word_boxes"] is True

        reset = [b for b in at.button if b.key == "reset_viz_settings_btn"]
        assert reset, "Reset visualization button not rendered"
        at = reset[0].click().run(timeout=30)

        # The click only opens a confirmation dialog; the reset itself
        # happens on the confirm click, one run later.
        confirm = [b for b in at.button if b.key == "reset_viz_confirm"]
        assert confirm, "Reset confirmation button not rendered"
        assert confirm[0].label == f"{ICONS['reset']} Reset it"
        at = confirm[0].click().run(timeout=30)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Re-seeded from controls._VIZ_WIDGET_DEFAULTS, not left deleted.
        assert at.session_state["global_show_word_boxes"] is False
        assert (
            at.session_state["global_saccade_width"]
            == controls._VIZ_WIDGET_DEFAULTS["global_saccade_width"]
        )

    def test_dismissed_reset_dialog_stays_closed(self):
        """✕ / Esc / a click outside closes the confirmation for good: the next
        rerun — any click in the app — must not open it again."""
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        at.session_state["global_saccade_width"] = 7.5
        at.run(timeout=30)

        reset = [b for b in at.button if b.key == "reset_viz_settings_btn"]
        at = reset[0].click().run(timeout=30)
        assert _open_dialog_titles(at) == ["Reset visualization?"]

        at = _dismiss_dialog(at, "Reset visualization?")
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert _open_dialog_titles(at) == []
        at.run(timeout=30)
        assert _open_dialog_titles(at) == []
        # Dismissing is not confirming.
        assert at.session_state["global_saccade_width"] == 7.5

        # …and the button still opens it, once, on the next click.
        reset = [b for b in at.button if b.key == "reset_viz_settings_btn"]
        at = reset[0].click().run(timeout=30)
        assert _open_dialog_titles(at) == ["Reset visualization?"]

    @pytest.mark.parametrize(
        "button",
        [
            "reset_viz_settings_btn",
            "design_save",
            "design_more_delete_"
            + controls.design_row_key("Mine").removeprefix("design_row_"),
        ],
    )
    def test_a_rail_dialog_and_a_waiting_check_never_share_a_run(self, button):
        """A post-load check another dialog displaced waits for a run that
        starts with nothing armed. ♻️ Reset, 💾 and a preset's 🗑 arm in their
        click's callback, so their click's run starts armed: their dialog opens
        alone, and the check follows once it closes."""
        at = _make_apptest(synthetic=True)
        at.session_state[controls.DESIGN_PRESETS_KEY] = {"Mine": {}}
        at.run(timeout=30)
        at.session_state[dialogs.WAITING_DIALOG_KEY] = dialogs.DatasetAdded(
            at.session_state["data_source_choice"]
        )
        (clicked,) = [b for b in at.button if b.key == button]
        at = clicked.click().run(timeout=30)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        (title,) = _open_dialog_titles(at)
        assert "Dataset added" not in title

        at = _dismiss_dialog(at, title)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        (title,) = _open_dialog_titles(at)
        assert "Dataset added" in title

    def test_reset_dialog_cancel_keeps_settings_and_closes(self):
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        at.session_state["global_saccade_width"] = 7.5
        at.run(timeout=30)

        reset = [b for b in at.button if b.key == "reset_viz_settings_btn"]
        at = reset[0].click().run(timeout=30)
        cancel = [b for b in at.button if b.key == "reset_viz_cancel"]
        assert cancel, "Reset dialog's Cancel button not rendered"
        at = cancel[0].click().run(timeout=30)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert _open_dialog_titles(at) == []
        at.run(timeout=30)
        assert _open_dialog_titles(at) == []
        assert at.session_state["global_saccade_width"] == 7.5

    def test_reset_visualization_keeps_trial_filters(self):
        """Scope check: filters are cleared from their own panel, not from here."""
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        at.session_state["filter_participants"] = ["nobody"]
        at.run(timeout=30)

        reset = [b for b in at.button if b.key == "reset_viz_settings_btn"]
        assert reset, "Reset visualization button not rendered"
        at = reset[0].click().run(timeout=30)

        # Click through the confirmation to actually reset.
        confirm = [b for b in at.button if b.key == "reset_viz_confirm"]
        assert confirm, "Reset confirmation button not rendered"
        at = confirm[0].click().run(timeout=30)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["filter_participants"] == ["nobody"]

    def test_clear_all_filters_button_clears_them(self):
        at = _make_apptest(synthetic=True)
        at.run(timeout=30)
        at.session_state["filter_participants"] = ["nobody"]
        at.run(timeout=30)

        clear = [b for b in at.button if b.key == "clear_all_filters_panel"]
        assert clear, "Clear all filters button not rendered"
        clear[0].click().run(timeout=30)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # Either dropped outright or re-seeded empty — both mean "no constraint".
        assert not (
            "filter_participants" in at.session_state
            and at.session_state["filter_participants"]
        )


class TestOpenTrialFromCorpusTable:
    """A per-trial row in Corpus Analysis can open that trial.

    The click arrives as a *callback*, before `main` rebuilds the trial pool, so
    it cannot seed the picker itself — `url_state.request_trial` parks it and
    `apply_pending_trial_selection` applies it once `combos` exists (the same
    hop a `?trial_id=` deep link takes). This pins the whole hop, since the two
    halves live in different modules and neither is meaningful alone.
    """

    def test_a_parked_request_lands_on_the_trial_and_the_scanpath_view(self):
        from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY

        at = _make_apptest()
        at.run(timeout=60)
        booted_on = at.session_state["single_trial_id"]
        assert booted_on, "no trial selected on boot"

        # Park a request for some *other* trial, exactly as the button's callback
        # does, while sitting on the view the button lives on.
        at.session_state["main_nav"] = "Corpus Analysis"
        at.run(timeout=60)

        target = "l7_183_2_1_1_Ele"
        assert target != picked_trial_id(booted_on)
        at.session_state[PENDING_TRIAL_KEY] = {
            "participant_id": None,
            "trial_id": target,
        }
        at.session_state["main_nav"] = "Scanpath Visualization"
        at.run(timeout=60)

        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert picked_trial_id(at.session_state["single_trial_id"]) == target
        # Consumed once it lands, so it can't re-apply over later navigation.
        assert PENDING_TRIAL_KEY not in at.session_state

    def test_a_reader_outside_the_pool_is_reported_not_substituted(self):
        """Open on a reading whose reader is not in the pool stays put and says
        why, rather than landing on another reader's trial of the same id."""
        from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY

        at = _make_apptest()
        at.run(timeout=60)
        booted_on = at.session_state["single_trial_id"]
        at.session_state[PENDING_TRIAL_KEY] = {
            "participant_id": "a-reader-who-is-not-here",
            "trial_id": booted_on,
        }
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state["single_trial_id"] == booted_on
        assert PENDING_TRIAL_KEY not in at.session_state
        assert any(
            "Couldn't open that trial" in str(w.value)
            and "a-reader-who-is-not-here" in str(w.value)
            for w in at.warning
        ), [w.value for w in at.warning]

    def test_a_profile_row_highlights_the_skipped_word_on_its_own_screen(
        self, monkeypatch
    ):
        from scanpath_studio.shared.session_keys import SELECTION_READING
        from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY

        monkeypatch.delenv("SCANPATH_EXPERIMENTAL", raising=False)
        at = _make_apptest()
        pin_view(at, "Corpus Analysis")
        at.run(timeout=90)
        at.session_state["single_animate"] = True
        at.session_state["single_compare_toggle"] = True
        at.session_state["global_x_field"] = "order_in_trial"
        at.session_state["global_y_field"] = "duration_ms"
        at.session_state["global_x_range"] = (0.0, 300.0)
        at.session_state["global_y_range"] = (0.0, 600.0)
        at.session_state[PENDING_TRIAL_KEY] = {
            "participant_id": "l7_183",
            "trial_id": "l7_183_2_2_1_Adv",
            "screen_id": "Questions",
            "word_id": 10,
        }
        pin_view(at, "Scanpath Visualization")
        at.run(timeout=90)
        assert not at.exception, at.exception
        state = at.session_state
        assert state[SELECTION_READING][1:] == (
            "l7_183",
            "l7_183_2_2_1_Adv",
            "Questions",
        )
        assert state["single_selected_words"] == ["10"]
        assert state["single_data_panel"] == "AOIs"
        assert not state["single_animate"] and not state["single_compare_toggle"]
        assert (state["global_x_field"], state["global_y_field"]) == ("x", "y")
        # The word spans x=1270–1346, y=154–261. Only x needs resetting.
        assert "global_x_range" not in state or state["global_x_range"] is None
        assert state["global_y_range"] == (0.0, 600.0)
        assert PENDING_TRIAL_KEY not in state

    def test_an_annotation_row_opens_its_screen(self):
        """Data Management → Annotations' **Open** on a screen annotation lands
        on that screen of the trial, and the table offers the button."""
        import pandas as pd

        from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY
        from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
        from scanpath_studio.shared.constants import VIEW_DATA
        from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY

        words, fixations = make_multipart_synthetic_data()
        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.session_state["_datasets"] = {
            "Two screens": {
                "words": words,
                "fixations": fixations,
                "raw_gaze": pd.DataFrame(),
                "filter_fields": [],
                "composite_trial_columns": [],
            }
        }
        at.session_state["data_source_choice"] = "Two screens"
        at.run()
        assert at.session_state["single_screen_id"] == "intro"

        at.session_state[ANNOTATIONS_STATE_KEY] = {
            ("synthetic", "multipart_demo", "question"): {
                "star": True,
                "tags": [],
                "note": "check",
            }
        }
        at.session_state["data_inspection_panel"] = "Annotations"
        at.session_state["main_nav"] = VIEW_DATA
        at.run()
        assert not at.exception, at.exception
        tables = [d.value for d in at.dataframe if "Note" in d.value.columns]
        assert tables and "Open" in tables[0].columns

        # What the row's callback parks (`annotations_ui._open_annotation`).
        at.session_state[PENDING_TRIAL_KEY] = {
            "participant_id": "synthetic",
            "trial_id": "multipart_demo",
            "screen_id": "question",
        }
        at.session_state["main_nav"] = "Scanpath Visualization"
        at.run()
        assert not at.exception, at.exception
        assert picked_trial_id(at.session_state["single_trial_id"]) == "multipart_demo"
        assert at.session_state["single_screen_id"] == "question"


class TestLazySubtabBodiesStillRender:
    """The four on-demand panels are exercised, not just gated.

    Comparisons / Line assignment / Export / Data Inspection render only when
    open, which is right for latency but takes ~460 lines of `tabs.py` out of
    every `AppTest` boot. `TestLazySubtabs` above pins the *gating*; these open
    each panel on the bundled demo and drive it far enough that its body
    actually runs — the two heaviest (the ten-algorithm drift grid and the
    same-text comparison) would otherwise never be executed by any test.

    On the bundled demo rather than the synthetic trial: Comparisons needs a
    column that can distinguish several readings of one text, and the drift
    algorithms need more than two text lines to have anything to assign.
    """

    def test_line_assignment_grid_renders_every_algorithm(self):
        from scanpath_studio.analysis.alignment import ALGORITHMS

        at = _make_apptest()
        at.run(timeout=120)
        at.session_state[SUBTAB_KEY] = SUBTAB_LINE_ASSIGNMENT
        at.run(timeout=120)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        # The 11 true-scale figures sit behind a toggle — the panel is expensive
        # even when open, so it doesn't draw until asked. Set it through session
        # state rather than `.set_value().run()`: driving a widget makes the tab
        # bar (itself a widget) fall back to its default, closing the very panel
        # under test, so the subtab has to be re-pinned on the same run anyway.
        grid = [t for t in at.toggle if "grid" in (t.label or "").lower()]
        assert grid, "the comparison-grid toggle should render"
        at.session_state["align_grid_show"] = True
        at.session_state[SUBTAB_KEY] = SUBTAB_LINE_ASSIGNMENT
        at.run(timeout=300)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The panels are Plotly figures embedded as HTML, which AppTest cannot
        # see into — so assert on the two things around them that only exist once
        # the grid body has run: the per-panel layout control, and the
        # sensitivity report, which is computed from real corrections.
        assert [s for s in at.slider if s.key == "align_grid_ncols"]
        reported = [
            df
            for df in (d.value for d in at.dataframe)
            if getattr(df, "columns", None) is not None
            and "average_y_correction" in df.columns
        ]
        assert reported, "the drift sensitivity report should render"
        assert not reported[0].empty
        # Every algorithm is named in the citations list the panel opens with.
        cited = " ".join(m.value for m in at.markdown).lower()
        assert not [a for a in ALGORITHMS if a not in cited]

    def test_comparisons_shows_trials_matching_the_selected_field(self):
        at = _make_apptest()
        at.run(timeout=120)
        at.session_state[SUBTAB_KEY] = SUBTAB_COMPARISONS
        at.run(timeout=300)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        picker = [s for s in at.selectbox if s.key == editor_key(at, "multi_gen_col")]
        assert picker, "the comparison-column picker should render"
        text = " ".join(m.value for m in at.markdown)
        assert "Matching trials" in text
        assert "Selected scanpath" not in text

    def test_export_and_data_inspection_bodies_run(self):
        at = _make_apptest()
        at.run(timeout=120)
        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
        at.run(timeout=120)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert [r for r in at.radio if r.label == "Trials to include"]

        pin_data_view(at)
        at.run(timeout=120)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert "Sample data" in [s.value for s in at.subheader]
        at.button(key="data_inspect_fixations").click()
        pin_data_view(at)
        at.run(timeout=120)
        assert "Fixations" in [h.value for h in at.subheader]
        assert at.dataframe


class TestAnimationExportRasterBranch:
    """The GIF/MP4 export panel's raster branch.

    `_render_animation_export` returns early for HTML, so ~100 lines — the
    Chrome pre-flight, the resolution and frame-cap controls, the render-time
    estimate, and the cache that keeps the download button alive across reruns —
    only run once a rasterized format is picked *and* the Export subtab is still
    open on that same run.
    """

    def _panel(self, at, fmt="GIF"):
        at.session_state["single_animate"] = True
        at.session_state["anim_export_format"] = fmt
        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
        return at.run(timeout=60)

    def test_it_warns_before_a_render_that_can_only_fail(self, monkeypatch):
        """The pre-flight: no Chrome, no raster export — say so up front."""
        from scanpath_studio.ui import tabs as tabs_module

        monkeypatch.setattr(tabs_module, "chrome_available", lambda: False)
        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        self._panel(at)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        warnings = " ".join(w.value for w in at.warning)
        assert "GIF export can't run here" in warnings
        # …and it still offers the controls, so the warning is advice, not a wall.
        assert [s for s in at.select_slider if s.label == "Resolution"]

    def test_a_render_failure_is_reported_rather_than_raised(self, monkeypatch):
        """A Kaleido failure must surface as an app message, not a traceback."""
        from scanpath_studio.figures.animation_export import AnimationExportError
        from scanpath_studio.ui import tabs as tabs_module

        monkeypatch.setattr(tabs_module, "chrome_available", lambda: True)

        def _boom(*a, **k):
            raise AnimationExportError("no browser here")

        monkeypatch.setattr(tabs_module, "export_animation", _boom)
        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        self._panel(at, fmt="MP4")
        render = [b for b in at.button if b.key == "anim_export_generate"]
        assert render, "the Render button should be offered"
        at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
        render[0].click().run(timeout=120)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        said = " ".join(w.value for w in at.warning) + " ".join(
            e.value for e in at.error
        )
        assert "no browser here" in said or "MP4" in said


class TestPendingTrialRequestDoesNotLinger:
    """A request the pool has answered "no" must not fire later.

    `apply_pending_trial_selection` holds a request over while `combos` is
    *empty* (still loading), because dropping it there would lose the click. Once
    the pool exists the answer is final either way: leaving an unmatched request
    parked would silently re-point the trial picker the moment an unrelated
    filter change happened to bring that trial into scope.
    """

    def test_an_unanswerable_request_survives_an_empty_pool(self):
        def _app():
            import pandas as pd
            import streamlit as st

            from scanpath_studio.ui.url_state import (
                PENDING_TRIAL_KEY,
                apply_pending_trial_selection,
            )

            st.session_state[PENDING_TRIAL_KEY] = {
                "participant_id": None,
                "trial_id": "nope",
            }
            apply_pending_trial_selection(pd.DataFrame())
            st.write("kept")

        from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY

        at = AppTest.from_function(_app)
        at.run(timeout=30)
        assert not at.exception, at.exception
        assert at.session_state[PENDING_TRIAL_KEY]["trial_id"] == "nope"

    def test_a_populated_pool_clears_the_request_even_when_it_misses(self):
        def _app():
            import pandas as pd
            import streamlit as st

            from scanpath_studio.ui.url_state import (
                PENDING_TRIAL_KEY,
                apply_pending_trial_selection,
            )

            st.session_state[PENDING_TRIAL_KEY] = {
                "participant_id": None,
                "trial_id": "nope",
            }
            combos = pd.DataFrame(
                {"participant_id": ["p1"], "trial_id": ["t1"], "text_id": ["x"]}
            )
            apply_pending_trial_selection(combos)
            st.write(PENDING_TRIAL_KEY in st.session_state)

        from scanpath_studio.ui.url_state import PENDING_TRIAL_KEY

        at = AppTest.from_function(_app)
        at.run(timeout=30)
        assert not at.exception, at.exception
        assert PENDING_TRIAL_KEY not in at.session_state


@pytest.mark.timeout(240)
class TestDeepLinkToAFilteredOutReader:
    """A ``?participant=&trial_id=`` link whose reader the filters exclude.

    It says why it could not land, is consumed rather than retried every rerun,
    and so does not jump the picker later when that reader re-enters the pool —
    the same contract as the in-app Open (`apply_pending_trial_selection`).
    """

    def test_reports_once_and_does_not_fire_when_the_reader_returns(self):
        participant = "l37_273"
        trial = "l37_273_2_2_2_Adv"
        at = _make_apptest()
        at.run(timeout=180)
        assert not at.exception, at.exception
        part = next(
            m for m in at.multiselect if m.key == editor_key(at, "filter_participants")
        )
        others = [p for p in part.options if p != participant]
        assert others, part.options
        part.set_value([others[0]])
        at.run(timeout=180)
        assert not at.exception, at.exception

        at.query_params["participant"] = participant
        at.query_params["trial_id"] = trial
        at.run(timeout=180)
        assert not at.exception, at.exception
        warnings = " ".join(str(w.value) for w in at.warning)
        assert "The link's trial couldn't be opened" in warnings
        assert f"participant {participant}'s trial {trial}" in warnings
        assert at.session_state["_url_trial_applied"] is True

        # The reader comes back into the pool: the consumed link stays put.
        at.session_state["filter_participants"] = []
        at.run(timeout=180)
        assert not at.exception, at.exception
        assert at.session_state["single_trial_id"] != trial
        warnings = " ".join(str(w.value) for w in at.warning)
        assert "The link's trial couldn't be opened" not in warnings


@pytest.mark.timeout(180)
class TestRecordingSetupGate(TestSetupWizard):
    """The Recording setup asks for real values but never holds the dataset
    back. It starts on the answers that invent nothing, says
    which lines are estimates or defaults, and records how each is known — so
    no uploaded dataset silently passes off a guess as a measurement."""

    def test_add_dataset_is_not_held_up_by_the_setup(self, monkeypatch):
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        finalize = next(b for b in at.button if b.key == "wizard_finalize")
        assert not finalize.disabled
        # The estimate is said to be one, with the ask for the real value.
        assert any(
            "**Screen** uses an estimated or default value" in c.value
            for c in at.caption
        )

        # Entering the screen answers the ask.
        at.session_state[_SETUP_MODE_KEYS["screen"]] = _SCREEN_KNOW
        at.run(timeout=60)
        assert not [c for c in at.caption if "an estimated or default value" in c.value]

        finalize = next(b for b in at.button if b.key == "wizard_finalize")
        finalize.click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        entry = at.session_state["_datasets"][at.session_state["data_source_choice"]]
        assert entry["setup"]["provenance"] == {
            "screen": "measured",
            "geometry": "skipped",
            "text": "measured",
        }
        # The dataset's setup reaches the figure when it is added.
        assert at.session_state["global_canvas_width"] == entry["setup"]["canvas_width"]
        assert at.session_state["global_scale_text_to_boxes"] is True

    def test_the_answers_ride_into_the_stored_dataset(self, monkeypatch):
        """The provenance travels with the dataset, not just the wizard — that is
        what lets a reader downstream tell an assumed monitor from a measured
        one."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        answer_setup_step(at)
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"

        entry = at.session_state["_datasets"][at.session_state["data_source_choice"]]
        setup = entry["setup"]
        assert setup["provenance"] == {
            "screen": "assumed",
            "geometry": "assumed",
            "text": "assumed",
        }
        # A stored upload records its geometry, so switching to one does not
        # leave the canvas on the previous source's monitor.
        assert setup["canvas_width"] == 2560

    def test_estimate_from_my_data_is_always_available_and_succeeds(self, monkeypatch):
        """*Estimate from my data* is always offered, and adding with it
        succeeds."""
        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state[_SETUP_MODE_KEYS["screen"]] = "Estimate from my data"
        at.session_state[_SETUP_MODE_KEYS["geometry"]] = (
            "Skip — I don't need visual-angle units"
        )
        at.session_state[_SETUP_MODE_KEYS["text"]] = "Use a default (16 px)"
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert not next(b for b in at.button if b.key == "wizard_finalize").disabled

        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        entry = at.session_state["_datasets"][at.session_state["data_source_choice"]]
        assert entry["setup"]["provenance"]["screen"] == "estimated"
        assert entry["setup"]["provenance"]["geometry"] == "skipped"
        # A skipped geometry group must not leave a derived number behind.
        from scanpath_studio.dataio.experimental_setup import SetupSnapshot

        assert SetupSnapshot.from_dict(entry["setup"]).px_per_degree is None

    def test_the_estimate_survives_an_untouched_save_changes(self, monkeypatch):
        """The wizard estimates from the normalized frames, so an EyeLink
        export's estimate is the data's own extent, not the 2560 × 1440 default
        its raw `IA_LEFT` / `CURRENT_FIX_X` columns would give; and ✅ Save
        changes with nothing touched on ✏️ Edit dataset keeps the saved screen
        rather than writing a fresh estimate over it."""
        from scanpath_studio.dataio.data import compute_canvas_size
        from scanpath_studio.shared.constants import DATASET_EDITOR_OPEN_KEY

        app = self._inject(monkeypatch)
        at = _make_apptest()
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.session_state[_SETUP_MODE_KEYS["screen"]] = "Estimate from my data"
        at.session_state[_SETUP_MODE_KEYS["geometry"]] = (
            "Skip — I don't need visual-angle units"
        )
        at.session_state[_SETUP_MODE_KEYS["text"]] = "Use a default (16 px)"
        at.run(timeout=60)
        next(b for b in at.button if b.key == "wizard_finalize").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        name = at.session_state["data_source_choice"]
        entry = at.session_state["_datasets"][name]
        # The estimate is the data's own extent, not the default screen.
        saved = (entry["setup"]["canvas_width"], entry["setup"]["canvas_height"])
        assert saved == compute_canvas_size(entry["words"], entry["fixations"])
        assert saved != (2560, 1440)

        # Make the stored data disagree with the saved estimate, as data edited
        # since the dataset was added would: the editor must still keep it.
        stored = dict(entry["setup"])
        stored["canvas_width"], stored["canvas_height"] = 3000, 2000
        at.session_state["_datasets"][name] = {**entry, "setup": stored}

        at.session_state[DATASET_EDITOR_OPEN_KEY] = name
        pin_data_view(at)
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        # The fresh estimate is offered, not applied.
        assert any(b.key == f"edit_{name}_setup_reestimate_btn" for b in at.button)
        next(b for b in at.button if b.key == f"remap_apply_{name}").click()
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        setup = at.session_state["_datasets"][name]["setup"]
        assert (setup["canvas_width"], setup["canvas_height"]) == (3000, 2000)
        assert setup["provenance"]["screen"] == "estimated"


class TestMetadataBelongsToItsDataset:
    """Through ``app.main``, a table attached to one dataset stays
    with it: the add wizard starts without it, another dataset does not see it,
    and it is back when its own dataset is selected again."""

    @staticmethod
    def _attached(at):
        from scanpath_studio.dataio import metadata as md

        try:
            return at.session_state[md.SESSION_KEY]
        except (KeyError, AttributeError):
            return None

    def test_a_table_stays_with_the_dataset_it_was_attached_to(self):
        import pandas as pd

        from scanpath_studio.dataio import metadata as md
        from scanpath_studio.ui import app

        at = _make_apptest(synthetic=True)
        at.run(timeout=60)
        at.session_state[md.SESSION_KEY] = md.Grain.PARTICIPANT.build(
            pd.DataFrame({"participant_id": ["p1"], "age": [30]}),
            "participant_id",
            source_name="synthetic-readers.csv",
        )
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state[md.OWNER_KEY] == SYNTHETIC_SOURCE

        # ➕ Add dataset: the new dataset has no tables of its own yet.
        at.session_state["data_source_choice"] = app.UPLOAD_CHOICE
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert self._attached(at) is None

        # Another dataset does not see it …
        at.session_state["_show_upload_wizard"] = False
        at.session_state["setup_complete"] = True
        at.session_state["_pending_source_choice"] = app.DEMO_CHOICE
        at.run(timeout=120)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        assert at.session_state[md.OWNER_KEY] == app.DEMO_CHOICE
        assert self._attached(at) is None

        # … and its own dataset has it back.
        at.session_state["_pending_source_choice"] = SYNTHETIC_SOURCE
        at.run(timeout=60)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        attached = self._attached(at)
        assert attached is not None
        assert attached.source_name == "synthetic-readers.csv"


class TestAnnotationsBelongToTheirDataset:
    """Through ``app.main``: star a trial on an
    uploaded copy of the demo, switch to the Bundled demo, and the same trial
    must show nothing; switch back and the star is there."""

    NAME = "QA Full"

    def _at(self, choice=None, carried=None):
        """A fresh app on ``choice``, carrying the annotation store keys over.

        A fresh ``AppTest`` per step, because AppTest cannot replay a trial
        picker whose option labels changed under it (a ★ appearing) — the flow
        test in ``test_apptest_flows`` works around the same limitation. The
        store keys ride along, so each step's first run still performs the swap
        in ``app.main`` from the dataset the last step left selected.
        """
        import pandas as pd

        from scanpath_studio import api
        from scanpath_studio.dataio.data import load_sample_data

        words, fixations = api.load_scanpath_data(
            *load_sample_data(), names="canonical"
        )
        at = AppTest.from_file(APP_SCRIPT)
        at.session_state["_datasets"] = {
            self.NAME: {
                "words": words,
                "fixations": fixations,
                "raw_gaze": pd.DataFrame(),
                "filter_fields": [],
                "composite_trial_columns": [],
            }
        }
        at.session_state["data_source_choice"] = choice or self.NAME
        for key, value in (carried or {}).items():
            at.session_state[key] = value
        at.run(timeout=120)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        return at

    @staticmethod
    def _carry(at) -> dict:
        import scanpath_studio.dataio.annotations as annotations_mod

        keys = (
            annotations_mod.ANNOTATIONS_STATE_KEY,
            annotations_mod.DATASET_STORE_KEY,
            annotations_mod.OWNER_KEY,
        )
        return {key: at.session_state[key] for key in keys if key in at.session_state}

    @staticmethod
    def _picker_options(at):
        return [
            str(option)
            for s in at.selectbox
            if s.key == editor_key(at, "single_trial_id")
            for option in s.options
        ]

    @staticmethod
    def _star_boxes(at):
        return [c for c in at.checkbox if c.key and c.key.startswith("annotrial_star_")]

    def test_a_star_on_one_dataset_is_not_on_another_with_the_same_ids(self):
        import scanpath_studio.dataio.annotations as annotations_mod
        from scanpath_studio.ui.app import DEMO_CHOICE

        at = self._at()
        assert at.session_state[annotations_mod.OWNER_KEY] == self.NAME
        stars = self._star_boxes(at)
        assert len(stars) == 1, [c.key for c in stars]
        stars[0].check()
        at.run(timeout=120)
        assert not at.exception, f"Streamlit exceptions: {at.exception}"
        store = dict(at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY])
        assert len(store) == 1 and next(iter(store.values()))["star"] is True
        assert any("★" in o for o in self._picker_options(at))

        # The Bundled demo has the same (participant, trial) ids — and no star.
        at = self._at(DEMO_CHOICE, self._carry(at))
        assert at.session_state[annotations_mod.OWNER_KEY] == DEMO_CHOICE
        assert at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY] == {}
        assert self._picker_options(at)
        assert not any("★" in o for o in self._picker_options(at))
        editor = self._star_boxes(at)
        assert editor and not any(c.value for c in editor)

        # Back on its own dataset, the star is back.
        at = self._at(self.NAME, self._carry(at))
        assert at.session_state[annotations_mod.OWNER_KEY] == self.NAME
        assert dict(at.session_state[annotations_mod.ANNOTATIONS_STATE_KEY]) == store
        assert any("★" in o for o in self._picker_options(at))


def test_column_detection_runs_once_per_table_not_on_every_rerun(monkeypatch):
    """Auto-detecting the mapping reads every value of the box columns,
    ~1.4 s on OneStop's IA report, and the answer depends only on the table — so
    a rerun that changes a plot setting must not work it out again."""
    from scanpath_studio.ui import app

    calls = {"words": 0, "fixations": 0}
    real_words, real_fix = app.propose_word_schema, app.propose_fixation_schema

    def counting(kind, real):
        def propose(frame):
            calls[kind] += 1
            return real(frame)

        return propose

    monkeypatch.setattr(app, "propose_word_schema", counting("words", real_words))
    monkeypatch.setattr(app, "propose_fixation_schema", counting("fixations", real_fix))
    at = _make_apptest(synthetic=True)
    at.run(timeout=60)
    assert not at.exception, f"Streamlit exceptions: {at.exception}"
    first = dict(calls)
    assert first["words"] >= 1 and first["fixations"] >= 1
    at.session_state["global_show_fixations"] = False
    at.run(timeout=60)
    at.run(timeout=60)
    assert not at.exception, f"Streamlit exceptions: {at.exception}"
    assert calls == first
