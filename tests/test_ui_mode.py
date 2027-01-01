from __future__ import annotations

import re

import pytest
from streamlit.testing.v1 import AppTest

from scanpath_studio.figures.code_snippet import SNIPPET_STATE_KEY
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.plots import _colorbar_owners
from scanpath_studio.shared import session_keys as sk
from scanpath_studio.shared.constants import VIEW_CORPUS, VIEW_DATA, VIEW_SCANPATH
from scanpath_studio.ui import dialogs, tabs, ui_mode
from scanpath_studio.ui.html_embed import scroll_to_section_script
from tests.conftest import (
    APP_SCRIPT,
    editor_key,
    find_keyed,
    iframe_sources,
    keys_around,
    page_nodes,
    pin_view,
)

SWITCH = "ui_mode_switch"
SYNTHETIC_SOURCE = "Synthetic test trial"


@pytest.mark.parametrize(
    ("param", "cookie", "expected"),
    [
        (None, None, "essentials"),
        (None, "full", "full"),
        ("full", "essentials", "full"),
        ("ESSENTIALS", "full", "essentials"),
        (" Full ", None, "full"),
        ("foo", "full", "full"),
        ("", None, "essentials"),
        ("foo", "bar", "essentials"),
    ],
)
def test_resolve_mode_precedence(param, cookie, expected):
    assert ui_mode.resolve_mode(param, cookie) == expected


@pytest.mark.parametrize("value", [None, 3, ["full"], b"full", object()])
def test_parse_mode_never_raises_on_a_non_string(value):
    assert ui_mode.parse_mode(value) is None


def test_seed_mode_reads_the_link_then_the_cookie():
    assert ui_mode.seed_mode({}, {sk.PARAM_UI: "full"}, {}) == "full"
    cookies = {sk.UI_MODE_COOKIE: "full"}
    assert ui_mode.seed_mode({}, {}, cookies) == "full"
    assert ui_mode.seed_mode({}, {}, {}) == "essentials"


def test_a_link_to_comparisons_opens_full_unless_it_names_a_mode():
    """Comparisons is only in Full, so a `match=` link opens there over the
    cookie's Essentials; the link's own `ui=` and the session's mode still win."""
    cookies = {sk.UI_MODE_COOKIE: "essentials"}
    match = {sk.PARAM_MATCH: "same_text"}
    assert ui_mode.seed_mode({}, match, cookies) == "full"
    assert ui_mode.seed_mode({}, {**match, sk.PARAM_UI: "junk"}, cookies) == "full"
    assert (
        ui_mode.seed_mode({}, {**match, sk.PARAM_UI: "essentials"}, {}) == "essentials"
    )
    session = {sk.UI_MODE: "essentials"}
    assert ui_mode.seed_mode(session, match, {}) == "essentials"
    assert ui_mode.seed_mode({}, {sk.PARAM_MATCH: ""}, cookies) == "essentials"


def test_seed_mode_writes_the_session_key():
    session: dict = {}
    ui_mode.seed_mode(session, {sk.PARAM_UI: "full"}, {})
    assert session[sk.UI_MODE] == "full"


def test_seed_mode_keeps_an_existing_session_choice():
    session = {sk.UI_MODE: "full"}
    assert ui_mode.seed_mode(session, {sk.PARAM_UI: "essentials"}, {}) == "full"


def test_cookie_script_sets_a_year_long_cookie():
    script = ui_mode.cookie_script("full")
    assert "sps_ui_mode=full" in script
    assert "max-age=31536000" in script and "path=/" in script
    assert "SameSite=Lax" in script


def test_cookie_script_only_embeds_a_valid_mode():
    script = ui_mode.cookie_script('x"; alert(1); "')
    assert "sps_ui_mode=essentials" in script and "alert" not in script


def test_seed_mode_prefers_this_sessions_choice_to_the_handshake_cookie():
    """The cookie Streamlit hands over is the one read when the page
    connected; a choice made since is in the session's cookie mode."""
    session = {ui_mode.COOKIE_MODE_KEY: "full"}
    cookies = {sk.UI_MODE_COOKIE: "essentials"}
    assert ui_mode.seed_mode(session, {}, cookies) == "full"
    # A link still wins, and junk falls through to the handshake cookie.
    session = {ui_mode.COOKIE_MODE_KEY: "full"}
    assert (
        ui_mode.seed_mode(session, {sk.PARAM_UI: "essentials"}, cookies) == "essentials"
    )
    session = {ui_mode.COOKIE_MODE_KEY: "junk"}
    assert ui_mode.seed_mode(session, {}, cookies) == "essentials"


def test_starting_over_keeps_the_chosen_mode(monkeypatch):
    """*Clear what is saved…* empties the session, but a mode the viewer
    picked with the switch comes back on the next run, not Essentials."""
    from unittest.mock import patch

    from scanpath_studio.ui import app

    session = {
        sk.UI_MODE: "full",
        ui_mode.CHOSEN_KEY: True,
        ui_mode.COOKIE_MODE_KEY: "full",
        "some_setting": 3,
    }
    monkeypatch.setattr(app, "clear_saved_work", lambda state: state.clear())
    with (
        patch.object(app.st, "session_state", session),
        patch.object(app.st, "query_params", {sk.PARAM_UI: "full"}),
    ):
        app._clear_and_start_over()
    assert "some_setting" not in session and sk.UI_MODE not in session
    handshake = {sk.UI_MODE_COOKIE: "essentials"}
    assert ui_mode.seed_mode(session, {}, handshake) == "full"
    assert session[ui_mode.CHOSEN_KEY] is True


def test_seed_mode_replaces_a_junk_session_value():
    session = {sk.UI_MODE: "junk"}
    assert ui_mode.seed_mode(session, {sk.PARAM_UI: "full"}, {}) == "full"
    assert session[sk.UI_MODE] == "full"


def test_ui_param_alone_is_not_a_link():
    assert not ui_mode.has_link_params({"ui": "essentials"})
    assert not ui_mode.has_link_params({"ui": "essentials", "v": "2"})
    assert not ui_mode.has_link_params({"v": "2"})
    assert ui_mode.has_link_params({"ui": "essentials", "trial_id": "t3"})
    assert not ui_mode.has_link_params({})


def test_mode_css_hides_the_other_mode():
    simple = ui_mode.mode_css("essentials")
    assert "st-key-adv_only_" in simple and "st-key-simple_only_" not in simple
    advanced = ui_mode.mode_css("full")
    assert "st-key-simple_only_" in advanced and "st-key-adv_only_" not in advanced
    assert "display: none !important" in simple


def _boot(
    view: str = VIEW_SCANPATH, mode: str | None = "essentials", *, menus=()
) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    if mode is None:
        del at.query_params["ui"]  # the conftest pins ?ui=full
    else:
        at.query_params["ui"] = mode
    for menu in menus:
        at.session_state[f"plot_menu_{menu}"] = True
    pin_view(at, view)
    at.run()
    assert not at.exception
    return at


def test_fresh_session_is_simple():
    at = _boot(mode=None)
    assert at.session_state["ui_mode"] == "essentials"
    assert at.segmented_control(key=editor_key(at, SWITCH)).value == "essentials"


#: Full draws a closed Stimulus menu's image uploader, so its key registers
#: there (``None`` with no file) and not in Essentials. An empty uploader holds
#: nothing a mode switch could lose.
_FULL_ONLY_UPLOADER = "global_stimulus_image_upload"


def test_switch_flips_mode_and_keeps_every_value():
    at = _boot()
    assert at.session_state["ui_mode"] == "essentials"
    prefixes = ("global_", "single_", "filter_")

    def snapshot() -> dict:
        return {
            k: at.session_state[k]
            for k in at.session_state
            if k.startswith(prefixes)
            and not (k == _FULL_ONLY_UPLOADER and at.session_state[k] is None)
        }

    before = snapshot()
    assert before
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("full").run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "full"
    assert at.session_state["_ui_mode_chosen"] is True
    assert snapshot() == before
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("essentials").run()
    assert at.session_state["ui_mode"] == "essentials"


def test_ui_param_does_not_write_the_cookie():
    at = _boot(mode="full")
    assert at.session_state["ui_mode"] == "full"
    assert "_ui_mode_chosen" not in at.session_state


def _switch_style(at: AppTest) -> str:
    """The ``<style>`` the switch's own container draws, which places it."""
    return " ".join(
        str(el.proto.body)
        for el in at.get("html")
        if ui_mode.SWITCH_BOX_KEY in str(el.proto.body)
    )


@pytest.mark.parametrize("view", [VIEW_SCANPATH, VIEW_CORPUS, VIEW_DATA])
def test_switch_is_drawn_on_every_view_but_shown_on_scanpath(view):
    at = _boot(view)
    # Drawn on every run, so nothing above a view shifts with the view.
    assert at.segmented_control(key=editor_key(at, SWITCH)).value == "essentials"
    style = _switch_style(at)
    assert ("position: fixed" in style) == (view == VIEW_SCANPATH)
    assert ("display: none !important" in style) == (view != VIEW_SCANPATH)


def test_switch_css_lifts_the_switch_into_the_top_bar():
    css = ui_mode.switch_css(visible=True)
    box = ".st-key-tour_grp_ui_mode"
    assert f"{box} {{ position: fixed;" in css
    assert f"z-index: {ui_mode.SWITCH_Z_INDEX}" in css
    assert 'data-testid="stMainMenu"' in css
    # Bigger than the default control: 1rem text, 2.5rem tall.
    assert "min-height: 2.5rem" in css and "font-size: 1rem" in css
    # Below the fallback width it is an in-flow, right-aligned row.
    assert f"@media (max-width: {ui_mode._SWITCH_FALLBACK_PX}px)" in css
    assert "align-items: flex-end" in css


def test_switch_stacks_between_the_header_and_the_tour():
    """Above Streamlit's header (999990), whose bar it sits in; under the tour's
    card and tab, so a running tour is never covered; under Streamlit's popovers
    and modals (1000060 and up)."""
    from scanpath_studio.ui import tour

    header, guide = 999990, 999995
    assert header < ui_mode.SWITCH_Z_INDEX < guide < 1000060
    assert f"z-index: {guide};" in tour._CARD_CSS
    assert f"z-index: {guide};" in tour._GUIDE_MOVE_CSS


def test_the_status_widget_moves_out_from_under_the_switch():
    """Streamlit's "Running…" widget would sit under the switch, but exists
    only during a run: it is shown below the top bar instead, and the switch
    keeps one place whatever runs."""
    css = ui_mode.switch_css(visible=True)
    assert (
        ".st-key-tour_grp_ui_mode { position: fixed; top: 10px; right: 3.75rem;" in css
    )
    # Nothing in the switch's own rules depends on the widget being mounted.
    assert ':has([data-testid="stStatusWidget"])' not in css
    assert (
        '[data-testid="stStatusWidget"] { position: fixed; top: 4.25rem; right: 1rem;'
        in css
    )
    # Only while the switch is in the bar: elsewhere the widget stays in it.
    assert "stStatusWidget" not in ui_mode.switch_css(visible=False)
    # The bar's menu cell is a fixed 200px; it grows to leave the switch room.
    plain, _ = _menu_cell_rem(css)
    assert plain * 16 > 200


def test_switch_css_moves_the_switch_left_of_cloud_toolbar_actions():
    """Community Cloud draws Fork / GitHub just left of the ⋮ menu, where the
    switch sits: the switch moves left of them, and only when there are any."""
    css = ui_mode.switch_css(visible=True)
    assert (
        '[data-testid="stToolbarActions"]:not(:empty)'
        " { width: 5.5rem; justify-content: flex-end; }" in css
    )
    assert (
        '.stApp:has([data-testid="stToolbarActions"]:not(:empty))'
        " .st-key-tour_grp_ui_mode { right: 9rem; }" in css
    )
    # The menu cell grows by at least the actions' width on top of the room it
    # already leaves the switch, so the actions don't run under the menu.
    plain, with_actions = _menu_cell_rem(css)
    actions = re.search(r'stToolbarActions"\]:not\(:empty\) \{ width: ([\d.]+)rem', css)
    assert with_actions >= plain + float(actions.group(1))
    assert "stToolbarActions" not in ui_mode.switch_css(visible=False)


def _menu_cell_rem(css: str) -> tuple[float, float]:
    """The widths, in rem, the switch's rules give the top bar's menu cell:
    without and with Community Cloud's toolbar actions beside it."""
    plain, with_actions = (
        float(width)
        for width in re.findall(
            r'stMainMenu"\]\) \{ width: ([\d.]+)rem !important; \}', css
        )
    )
    return plain, with_actions


def test_the_cookie_script_takes_no_room_in_the_switch_box():
    """The script that writes the cookie appears only once the switch is
    used; its frame sits in a container that takes no room, so the box the
    switch is sized and placed by is the same before and after a click."""
    rule = (
        f".st-key-{ui_mode.COOKIE_BOX_KEY} {{ position: absolute; width: 0;"
        " height: 0; overflow: hidden; }"
    )
    assert rule in ui_mode.switch_css(visible=True)
    assert rule in ui_mode.switch_css(visible=False)
    at = _boot()
    # In the switch's box on every run, empty until the switch is used.
    assert keys_around(at, ui_mode.COOKIE_BOX_KEY)[-1] == ui_mode.SWITCH_BOX_KEY
    cookie, _ = find_keyed(at, ui_mode.COOKIE_BOX_KEY)
    assert not list(page_nodes(cookie))
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("full").run()
    assert not at.exception
    cookie, _ = find_keyed(at, ui_mode.COOKIE_BOX_KEY)
    assert any("sps_ui_mode" in doc for doc in iframe_sources(cookie))


def test_switch_is_hidden_outside_scanpath():
    css = ui_mode.switch_css(visible=False)
    assert "display: none !important" in css
    assert "position: fixed" not in css


def test_deselecting_the_switch_keeps_the_mode():
    at = _boot()
    at.segmented_control(key=editor_key(at, SWITCH)).set_value(None).run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "essentials"
    assert "_ui_mode_chosen" not in at.session_state


def _has_cookie_embed(at: AppTest) -> bool:
    return any("sps_ui_mode" in str(el.proto) for el in at.get("iframe"))


def test_cookie_iframe_is_drawn_only_after_a_click():
    at = _boot()
    assert not _has_cookie_embed(at)
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("full").run()
    assert _has_cookie_embed(at)


def test_more_lists_cover_the_spec():
    more = ui_mode.MORE_IN_ADVANCED
    assert set(more) == {"picker", "rail", "subtabs"}

    def titles(area: str) -> str:
        return " | ".join(title for _, title, _ in more[area]).lower()

    for word in ("filter", "sort", "slider", "trial summary table"):
        assert word in titles("picker")
    for word in (
        "playback",
        "compare",
        "layers",
        "filters & highlights",
        "axes",
        "figure",
        "my presets",
    ):
        assert word in titles("rail")
    assert [title for _, title, _ in more["subtabs"]] == [
        "Annotations",
        "Stimulus & context",
        "Comparisons",
        "Export bundle",
    ]
    # Each subtab row wears the icon of the Full subtab it opens.
    subtab_icons = [
        tabs.SUBTAB_ANNOTATIONS,
        tabs.SUBTAB_STIMULUS,
        tabs.SUBTAB_COMPARISONS,
        tabs.SUBTAB_EXPORT,
    ]
    assert [icon for icon, _, _ in more["subtabs"]] == [
        label.split(" ", 1)[0] for label in subtab_icons
    ]
    assert all(line.strip() for items in more.values() for *_, line in items)


@pytest.mark.parametrize(
    "index, target",
    [
        (0, tabs.SUBTAB_ANNOTATIONS),
        (1, tabs.SUBTAB_STIMULUS),
        (2, tabs.SUBTAB_COMPARISONS),
        (3, tabs.SUBTAB_EXPORT),
    ],
)
def test_a_more_row_opens_its_destination_in_full(index, target):
    at = _boot()
    at.session_state["single_subtab"] = tabs.SUBTAB_MORE
    at.run()
    at.button(key=f"more_subtabs_tool_{index}").click().run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "full"
    assert at.session_state["single_subtab"] == target
    if target == tabs.SUBTAB_EXPORT:
        bundle = next(e for e in at.expander if e.label == "Export bundle")
        assert bundle.proto.expanded and not bundle.proto.id


def test_a_shortcut_with_no_dataset_selects_only_the_empty_tab_bar(monkeypatch):
    monkeypatch.setenv("SCANPATH_OPEN_EMPTY", "1")
    at = _boot()
    at.session_state["single_no_dataset_subtab"] = tabs.SUBTAB_MORE
    at.run()
    at.button(key="more_subtabs_tool_1").click().run()
    assert not at.exception
    assert at.session_state["single_no_dataset_subtab"] == tabs.SUBTAB_STIMULUS
    assert "single_subtab" not in at.session_state


def test_more_button_switches_to_advanced():
    at = _boot()
    at.button(key="more_to_advanced_picker").click().run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "full"
    assert at.session_state["_ui_mode_chosen"] is True
    assert at.segmented_control(key=editor_key(at, SWITCH)).value == "full"


@pytest.mark.parametrize("index", range(4))
def test_every_picker_tool_opens_full_mode(index):
    at = _boot()
    at.button(key=f"more_picker_tool_{index}").click().run()
    assert not at.exception
    assert at.segmented_control(key=editor_key(at, SWITCH)).value == "full"


@pytest.mark.parametrize(
    ("style", "name", "limits"),
    [
        ("Word boxes", "heatmap colorbar", "word_heatmap_range"),
        ("Smoothed", "Fixation heatmap", "smoothed_heatmap_range"),
    ],
)
def test_heatmap_range_follows_the_selected_reading(monkeypatch, style, name, limits):
    charts = {}

    def chart(fig, *, key, **kwargs):
        charts[key] = fig

    monkeypatch.setattr(tabs, "render_true_scale_chart", chart)
    at = _boot(mode="full", menus=("heatmap",))
    at.button(key="viz_view_heatmap").click().run()
    at.session_state["global_heatmap_style"] = style
    at.run()
    bar = next(t for t in charts["single"].data if t.name == name)
    at.button(key="pin_word_heatmap_range").click().run()
    at.button(key="single_next_trial").click().run()
    assert not at.exception
    pinned = next(t for t in charts["single"].data if t.name == name)
    assert pinned.meta[limits] == bar.meta[limits]
    (colorbar,) = _colorbar_owners(charts["single"])
    assert "fixed range" in colorbar.colorbar.title.text


def test_simple_picker_keeps_every_widget_alive():
    at = _boot()
    assert (
        at.select_slider(key=editor_key(at, "single_trial_id", "__slider")) is not None
    )
    popovers = {p.key for p in at.get("popover")}
    assert {"iconpop_sort_trial_single", "iconpop_filter_trials"} <= popovers
    assert "iconpop_more_picker" in popovers


def test_simple_single_trial_dataset_does_not_crash():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["ui"] = "essentials"
    at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
    pin_view(at, VIEW_SCANPATH)
    at.run()
    assert not at.exception
    assert "iconpop_more_picker" in {p.key for p in at.get("popover")}


def test_simple_css_collapses_the_slider_column():
    css = ui_mode.mode_css("essentials")
    assert "stColumn" in css and "st-key-adv_only_trial_slider" in css
    assert "st-key-adv_only_trial_slider" not in ui_mode.mode_css("full")


def test_compare_pickers_are_never_hidden_in_simple():
    from scanpath_studio.ui import trial_picker

    class Host:
        def container(self, key):
            return ("container", key)

    host = Host()
    assert trial_picker._advanced_part(host, "trial_sort", "single_compare") is host
    assert trial_picker._advanced_part(host, "trial_sort", "single") == (
        "container",
        "adv_only_trial_sort",
    )


def test_simple_css_drops_the_cell_of_the_hidden_sort():
    css = ui_mode.mode_css("essentials")
    assert "st-key-adv_only_trial_sort" in css
    assert ":first-child:has(" in css and "margin-left: 0 !important" in css
    assert "st-key-adv_only_trial_sort" not in ui_mode.mode_css("full")


def test_more_triggers_are_muted_by_the_stylesheet():
    from scanpath_studio.ui.styles import get_app_css

    css = " ".join(get_app_css().split())
    rule = css.split(
        '[class*="st-key-iconpop_more_"] [data-testid="stPopoverButton"] {'
    )
    assert len(rule) == 2
    body = rule[1].split("}", 1)[0]
    assert "opacity: 0.72" in body and "var(--sps-border)" in body


def _tile_type(at: AppTest, name: str) -> str:
    return at.button(key=f"viz_view_{name}").proto.type


@pytest.mark.parametrize("still", ["heatmap", "illustration", "gaze_over_time"])
def test_the_animation_tile_replays_the_scanpath_from_a_still_view(still):
    """One preset tile is lit at a time: Replay is the replayed scanpath,
    Scanpath the static one."""
    at = _boot()
    at.button(key=f"viz_view_{still}").click().run()
    assert _lit_tiles(at) == [still]
    at.button(key="viz_view_animation").click().run()
    assert not at.exception
    assert at.session_state["single_animate"] is True
    assert at.session_state["_quick_view_selection"] == "scanpath"
    assert at.session_state["global_show_heatmap"] is False
    assert at.toggle(key=editor_key(at, "single_animate")).value
    assert _lit_tiles(at) == ["animation"]
    at.button(key="viz_view_scanpath").click().run()
    assert not at.exception
    assert at.session_state["single_animate"] is False
    assert _lit_tiles(at) == ["scanpath"]


def test_the_lit_animation_tile_stays_on_when_clicked():
    at = _boot()
    assert _lit_tiles(at) == ["animation"]
    at.button(key="viz_view_animation").click().run()
    assert not at.exception
    assert at.session_state["single_animate"] is True
    assert _lit_tiles(at) == ["animation"]


def test_the_animation_tile_replays_a_hand_edited_design_as_it_is():
    at = _boot(mode="full", menus=("fix",))
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
    at.color_picker(key=editor_key(at, "global_fixation_color")).pick("#123456").run()
    assert _lit_tiles(at) == ["custom"]
    at.button(key="viz_view_animation").click().run()
    assert not at.exception
    assert at.session_state["single_animate"] is True
    assert at.session_state["_quick_view_selection"] == "custom"
    assert at.session_state["global_fixation_color"] == "#123456"
    assert _lit_tiles(at) == ["animation"]
    at.button(key="viz_view_custom").click().run()
    assert at.session_state["single_animate"] is False
    assert at.session_state["global_fixation_color"] == "#123456"
    assert _lit_tiles(at) == ["custom"]


def test_essentials_leaves_a_saved_presets_replay_by_the_animation_tile():
    """A saved preset has no tile in the grid, and Essentials has no Playback
    switch: the lit Replay tile brings back its still figure."""
    at = _boot(mode="full")
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
    at.button(key="viz_view_heatmap").click().run()
    at.session_state[dialogs.OPEN_DIALOG_KEY] = dialogs.SavePreset()
    at.run()
    at.button(key="design_save_go").click().run()
    assert not at.exception
    saved = at.session_state["_quick_view_selection"]
    assert saved.startswith("design:")
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("essentials").run()
    assert _lit_tiles(at) == ["animation"]
    name = saved.removeprefix("design:")
    assert (
        at.button(key="viz_view_animation").help
        == f"Stop the replay and return to “{name}”."
    )
    at.button(key="viz_view_animation").click().run()
    assert not at.exception
    assert at.session_state["single_animate"] is False
    assert at.session_state["_quick_view_selection"] == saved
    assert at.session_state["global_show_heatmap"] is True
    assert _lit_tiles(at) == []


@pytest.mark.parametrize(
    ("tile", "playback", "folded"),
    [
        ("scanpath", True, "Replay"),
        ("heatmap", True, "Heatmap + Replay"),
        ("heatmap", False, "Heatmap"),
    ],
)
def test_the_folded_presets_line_names_the_replay(tile, playback, folded):
    at = _boot(mode="full")
    at.button(key=f"viz_view_{tile}").click().run()
    at.toggle(key=editor_key(at, "single_animate")).set_value(playback).run()
    at.button(key="rail_view_fold").click().run()
    assert not at.exception
    assert any(f">Presets · {folded}</div>" in m.value for m in at.markdown)


def test_playback_over_a_heatmap_lights_replay_and_returns_to_it():
    """Full's Playback switch replays whatever layers are on; the grid lights
    Replay while it plays and the design's tile again after."""
    at = _boot(mode="full")
    at.button(key="viz_view_heatmap").click().run()
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    assert not at.exception
    assert at.session_state["global_show_heatmap"] is True
    assert at.toggle(key=editor_key(at, "global_show_fixations")).value is True
    assert at.session_state["_quick_view_selection"] == "heatmap"
    assert _lit_tiles(at) == ["animation"]
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
    assert not at.exception
    assert _lit_tiles(at) == ["heatmap"]
    assert at.toggle(key=editor_key(at, "global_show_heatmap")).value is True
    assert at.toggle(key=editor_key(at, "global_show_fixations")).value is False
    assert at.toggle(key=editor_key(at, "global_show_saccades")).value is False


def test_saccades_only_replay_keeps_a_hand_edited_scanpath():
    at = _boot(mode="full", menus=("sac",))
    at.slider(key=editor_key(at, "global_saccade_width")).set_value(4.5).run()
    at.toggle(key=editor_key(at, "global_show_fixations")).set_value(False).run()
    for replay in (True, False):
        at.toggle(key=editor_key(at, "single_animate")).set_value(replay).run()
        assert not at.exception
        assert _lit_tiles(at) == (["animation"] if replay else ["custom"])
        assert not at.toggle(key=editor_key(at, "global_show_fixations")).value
        assert at.toggle(key=editor_key(at, "global_show_saccades")).value
        figure = at.session_state[SNIPPET_STATE_KEY]
        assert figure.mode is (Mode.REPLAY if replay else Mode.STATIC)
        assert figure.settings["show_fixations"] is False
        assert figure.settings["show_saccades"] is True
        assert figure.settings["saccade_width"] == 4.5


@pytest.mark.parametrize("name", ["heatmap", "illustration"])
def test_viz_view_static_tiles_turn_animate_off(name):
    at = _boot()
    assert at.session_state["single_animate"] is True
    at.button(key=f"viz_view_{name}").click().run()
    assert not at.exception
    assert at.session_state["single_animate"] is False
    if name == "heatmap":
        assert at.session_state["global_show_heatmap"] is True
    else:
        assert at.session_state["global_fixation_snap_to_line"] is True
    assert _tile_type(at, name) == "primary"
    assert not at.toggle(key=editor_key(at, "single_animate")).value


@pytest.mark.parametrize("mode", ["essentials", "full"])
def test_both_modes_draw_one_grid_and_palette(mode):
    at = _boot(mode=mode)
    names = [
        btn.label
        for btn in at.button
        if btn.key
        in {
            "viz_view_gaze_over_time",
            "viz_view_custom",
            "viz_view_scanpath",
            "viz_view_heatmap",
            "viz_view_illustration",
        }
    ]
    assert names == ["Scanpath", "Heatmap", "Illustration", "Gaze over time", "Custom"]
    assert at.button(key="viz_view_animation").label == "Replay"
    assert at.button(key="viz_palette_default_colorblind_safe").proto.type == "primary"
    assert at.button(key="viz_palette_print_grayscale").label == "Grayscale"
    assert at.toggle(key=editor_key(at, "single_compare_toggle")) is not None
    assert at.toggle(key=editor_key(at, "global_show_fixations")) is not None
    assert "iconpop_more_rail" in {p.key for p in at.get("popover")}


def test_animation_preserves_custom_scanpath_and_comparison_across_modes():
    at = _boot(mode="full", menus=("fix",))
    at.color_picker(key=editor_key(at, "global_fixation_color")).pick("#123456").run()
    at.toggle(key=editor_key(at, "single_compare_toggle")).set_value(True).run()
    selection = at.session_state["single_compare_trial"]
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    at.select_slider(key=editor_key(at, "single_playback_speed")).set_value(2.0).run()
    for mode in ("essentials", "full"):
        at.segmented_control(key=editor_key(at, SWITCH)).set_value(mode).run()
        assert not at.exception
        assert at.toggle(key=editor_key(at, "single_animate")).value
        assert _lit_tiles(at) == ["animation"]
        assert at.session_state["_quick_view_selection"] == "custom"
        assert at.session_state["global_fixation_color"] == "#123456"
        assert at.session_state["global_palette"] == "Custom"
        assert at.session_state["single_playback_speed"] == 2.0
        assert at.session_state["single_compare_toggle"]
        assert at.session_state["single_compare_trial"] == selection
    at.button(key="viz_view_scanpath").click().run()
    assert _lit_tiles(at) == ["scanpath"]
    assert at.session_state["global_fixation_color"] == "#123456"
    assert at.session_state["single_compare_toggle"]


@pytest.mark.parametrize("mode", ["essentials", "full"])
def test_replay_settings_leave_the_view_highlighted(mode):
    """How the replay plays is not part of the design: changing it keeps
    Replay lit on the same design, and Essentials does not list it as a
    setting from Full."""
    at = _boot(mode=mode)
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    assert _lit_tiles(at) == ["animation"]
    at.select_slider(key=editor_key(at, "single_playback_speed")).set_value(2.0).run()
    at.checkbox(key=editor_key(at, "global_autoplay")).uncheck().run()
    _smoothness(at).set_value("Fine").run()
    assert not at.exception
    assert _lit_tiles(at) == ["animation"]
    assert at.session_state["_quick_view_selection"] == "scanpath"
    assert "hidden_note_to_advanced" not in {button.key for button in at.button}
    at.button(key="viz_view_heatmap").click().run()
    assert _lit_tiles(at) == ["heatmap"]
    assert at.session_state["single_playback_speed"] == 2.0
    assert at.session_state["global_autoplay"] is False
    assert at.session_state["global_anim_quality"] == "Fine"


def _custom_dialog_open(at: AppTest) -> bool:
    return (
        dialogs.OPEN_DIALOG_KEY in at.session_state
        and at.session_state[dialogs.OPEN_DIALOG_KEY] == dialogs.CustomPreset()
    )


@pytest.mark.parametrize("mode", ["full", "essentials"])
def test_custom_with_nothing_to_bring_back_shows_the_way_to_the_settings(mode):
    """No hand-set figure yet: Custom keeps the figure and its highlight, and
    explains instead; its button opens Customize (in Full) and scrolls there."""
    at = _boot(mode=mode)
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
    at.session_state["_rail_folded_sections"] = frozenset({"customize"})
    at.run()
    before = {
        key: at.session_state[key]
        for key in ("global_show_fixations", "global_show_saccades", "global_palette")
    }
    at.button(key="viz_view_custom").click().run()
    assert not at.exception
    assert _custom_dialog_open(at)
    assert _lit_tiles(at) == ["scanpath"]
    assert {key: at.session_state[key] for key in before} == before
    keys = {button.key for button in at.button}
    assert "custom_preset_save" not in keys  # nothing of its own to save
    show = at.button(key="custom_preset_show")
    assert show.label == ("Show the settings" if mode == "full" else "Switch to Full")
    show.click().run()
    assert not at.exception
    assert not _custom_dialog_open(at)
    assert at.session_state["ui_mode"] == "full"
    assert "customize" not in at.session_state["_rail_folded_sections"]
    scroll = scroll_to_section_script("rail_customize_section")
    assert any(scroll in doc for doc in iframe_sources(at._tree))
    at.run()
    assert not any(scroll in doc for doc in iframe_sources(at._tree))
    assert _lit_tiles(at) == ["scanpath"]


def test_custom_during_a_replay_with_nothing_to_bring_back_ends_it_and_explains():
    at = _boot(mode="essentials")
    assert at.session_state["single_animate"] is True
    at.button(key="viz_view_custom").click().run()
    assert not at.exception
    assert at.session_state["single_animate"] is False
    assert _custom_dialog_open(at)
    assert _lit_tiles(at) == ["scanpath"]


def test_the_lit_custom_tile_offers_to_save_its_figure():
    at = _boot(mode="full", menus=("fix",))
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
    at.color_picker(key=editor_key(at, "global_fixation_color")).pick("#123456").run()
    assert _lit_tiles(at) == ["custom"]
    at.button(key="viz_view_custom").click().run()
    assert _custom_dialog_open(at)
    at.button(key="custom_preset_save").click().run()
    assert not at.exception
    assert at.session_state[dialogs.OPEN_DIALOG_KEY] == dialogs.SavePreset()
    assert at.session_state["global_fixation_color"] == "#123456"
    assert _lit_tiles(at) == ["custom"]


def test_custom_brings_back_its_figure_without_a_dialog():
    at = _boot(mode="full", menus=("fix",))
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
    at.color_picker(key=editor_key(at, "global_fixation_color")).pick("#123456").run()
    at.button(key="viz_view_heatmap").click().run()
    at.button(key="viz_view_custom").click().run()
    assert not _custom_dialog_open(at)
    assert _lit_tiles(at) == ["custom"]
    assert at.session_state["global_fixation_color"] == "#123456"
    # Lit, it has nothing more to bring back; Close changes nothing.
    at.button(key="viz_view_custom").click().run()
    assert _custom_dialog_open(at)
    at.button(key="custom_preset_close").click().run()
    assert not _custom_dialog_open(at)
    assert _lit_tiles(at) == ["custom"]


@pytest.mark.parametrize("compare", [True, False], ids=["on", "off"])
def test_the_custom_tile_leaves_compare_as_it_is(compare):
    """Compare is a way of viewing the figure: like every other tile, Custom
    brings back its own design without switching Compare on or off."""
    at = _boot(mode="full", menus=("fix",))
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
    at.color_picker(key=editor_key(at, "global_fixation_color")).pick("#123456").run()
    at.toggle(key=editor_key(at, "single_compare_toggle")).set_value(not compare).run()
    assert _lit_tiles(at) == ["custom"]
    at.button(key="viz_view_heatmap").click().run()
    at.toggle(key=editor_key(at, "single_compare_toggle")).set_value(compare).run()
    assert _lit_tiles(at) == ["heatmap"]
    at.button(key="viz_view_custom").click().run()
    assert not at.exception
    assert _lit_tiles(at) == ["custom"]
    assert at.session_state["global_fixation_color"] == "#123456"
    assert at.session_state["single_compare_toggle"] is compare
    assert at.toggle(key=editor_key(at, "single_compare_toggle")).value is compare


@pytest.mark.parametrize("cross_dataset", [False, True])
def test_comparison_highlights_its_scanpath_and_remembers_the_illustration(
    cross_dataset,
):
    at = _boot(mode="full")
    if cross_dataset:
        at.session_state["data_source_choice"] = SYNTHETIC_SOURCE
        at.session_state[sk.COMPARE_SOURCE_STATE_KEY] = "Bundled demo"
        at.run()
    at.button(key="viz_view_illustration").click().run()
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    at.toggle(key=editor_key(at, "single_compare_toggle")).set_value(True).run()
    if cross_dataset:
        assert at.session_state[sk.COMPARE_SOURCE_STATE_KEY] == "Bundled demo"
    at.toggle(key=editor_key(at, "single_animate")).set_value(False).run()
    assert _lit_tiles(at) == ["scanpath"]
    assert at.button(key="viz_view_illustration").disabled
    at.toggle(key=editor_key(at, "single_compare_toggle")).set_value(False).run()
    assert _lit_tiles(at) == ["illustration"]


#: A control in each mode-only part of the Scanpath view → the container that
#: holds the part: the rail's and the trial picker's Full-only parts, then the
#: ＋ More lists that stand in for them in Essentials.
_MODE_ONLY_PARTS = {
    "single_animate": "adv_only_rail_animation",
    "design_shell": "adv_only_rail_designs",
    "plot_setting_finder": "adv_only_plot_editor",
    "iconpop_filter_trials": "adv_only_trial_filters",
    "iconpop_chip_fields": "adv_only_chip_fields",
    "tour_grp_chips": f"adv_only_{ui_mode.TRIAL_CHIPS}",
    "iconpop_sort_trial_single": f"adv_only_{ui_mode.TRIAL_SORT}",
    "single_trial_pos": f"adv_only_{ui_mode.TRIAL_SLIDER}",
    "iconpop_more_rail": "simple_only_rail_more",
    "iconpop_more_picker": "simple_only_picker_more",
}


@pytest.mark.parametrize("mode", ["essentials", "full"])
def test_mode_only_parts_sit_in_the_containers_mode_css_hides(mode):
    """Each mode-only part is drawn in both modes, inside the container whose
    key `mode_css` hides in the other mode — so a switch changes what shows,
    never what is drawn, and no widget loses its value."""
    at = _boot(mode=mode)
    for control, container in _MODE_ONLY_PARTS.items():
        assert container in keys_around(at, control), control
    other = "simple_only_" if mode == "full" else "adv_only_"
    assert f'[class*="st-key-{other}"] {{ display: none !important; }}' in (
        ui_mode.mode_css(mode)
    )


@pytest.mark.parametrize("mode", ["essentials", "full"])
def test_both_modes_show_undo_redo_and_reset(mode):
    at = _boot(mode=mode)
    for key in ("viz_undo", "viz_redo", "reset_viz_settings_btn"):
        around = keys_around(at, key)
        assert "plot_reset_footer" in around, key
        assert not any(k.startswith(("adv_only_", "simple_only_")) for k in around)
    at.button(key="viz_view_heatmap").click().run()
    assert at.session_state["global_show_heatmap"] is True
    at.button(key="viz_undo").click().run()
    assert not at.exception
    assert not at.session_state["global_show_heatmap"]


def _open_gaze_dataset(words, fixations, gaze, *, mode: str = "essentials") -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["ui"] = mode
    pin_view(at, VIEW_SCANPATH)
    at.session_state["_datasets"] = {
        "Gaze": {
            "words": words,
            "fixations": fixations,
            "raw_gaze": gaze,
            "filter_fields": [],
            "composite_trial_columns": [],
        }
    }
    at.session_state["data_source_choice"] = "Gaze"
    at.run()
    assert not at.exception, at.exception
    return at


def _assert_tiles_follow_the_replay_request(at: AppTest) -> None:
    """The tiles follow the replay request, on the Scanpath design, also for
    a trial whose replay can't be drawn (the figure's note says why)."""
    requested = at.session_state["single_animate"]
    for expected in (not requested, requested):
        at.toggle(key=editor_key(at, "single_animate")).set_value(expected).run()
        assert not at.exception, at.exception
        assert at.session_state["single_animate"] == expected
        assert at.session_state["_quick_view_selection"] == "scanpath"
        assert at.toggle(key=editor_key(at, "single_animate")).value == expected
        assert _lit_tiles(at) == (["animation"] if expected else ["scanpath"])


def test_raw_gaze_only_trial_in_simple_stays_on_the_scanpath_design():
    import pandas as pd

    import scanpath_studio as sps
    from scanpath_studio import api

    words, fixations = api.load_scanpath_data(
        *sps.load_sample_data(names="canonical"), names="canonical"
    )
    gaze = api.load_sample_raw_gaze(names="canonical")
    # One reading's samples, screens and all, under a trial id of their own.
    first = gaze["trial_id"].eq(gaze["trial_id"].iloc[0])
    extra = gaze[first].assign(trial_id="samples_only", unique_trial_id="samples_only")
    at = _open_gaze_dataset(words, fixations, pd.concat([gaze, extra]))
    picker = at.selectbox(key=editor_key(at, "single_trial_id"))
    picker.set_value(next(o for o in picker.options if "samples_only" in str(o)))
    at.run()
    assert not at.exception, at.exception
    assert "samples_only" in str(at.session_state["single_trial_id"])
    # The trial has no fixations: the fixation layer greys for it.
    assert at.toggle(key=editor_key(at, "global_show_fixations")).disabled
    assert at.session_state["single_animate"] is True
    assert _lit_tiles(at) == ["animation"]
    _assert_tiles_follow_the_replay_request(at)


def _open_samples_only(mode: str = "essentials") -> AppTest:
    from scanpath_studio import api
    from scanpath_studio.dataio.data import empty_fixations_frame, empty_words_frame

    return _open_gaze_dataset(
        empty_words_frame(),
        empty_fixations_frame(),
        api.load_sample_raw_gaze(names="canonical"),
        mode=mode,
    )


SIMPLE_TILES = ("scanpath", "heatmap", "illustration", "gaze_over_time", "custom")
#: Every preset tile, Replay first as the grid draws it.
ALL_TILES = ("animation", *SIMPLE_TILES)


def _smoothness(at: AppTest):
    """The replay's Smoothness selectbox, drawn under a shadow key that moves."""
    return next(box for box in at.selectbox if box.key.startswith("_anim_quality__w"))


def _lit_tiles(at: AppTest) -> list[str]:
    return [name for name in ALL_TILES if _tile_type(at, name) == "primary"]


def test_samples_only_dataset_opens_simple_on_the_scanpath_design():
    """The raw-gaze layer the dataset turns on is its default, not a setting
    shaped in Full, so a fresh session stays on the Scanpath design."""
    at = _open_samples_only()
    assert at.session_state["global_show_raw_gaze"] is True
    assert at.session_state["single_animate"] is True
    assert _lit_tiles(at) == ["animation"]
    assert at.session_state["_quick_view_selection"] == "scanpath"
    _assert_tiles_follow_the_replay_request(at)
    assert at.session_state["global_show_raw_gaze"] is True


def test_samples_only_dataset_in_full_highlights_the_same_view():
    at = _open_samples_only("full")
    assert _lit_tiles(at) == ["scanpath"]
    assert at.session_state["global_show_raw_gaze"]


@pytest.mark.parametrize(
    ("mode", "hidden"), [("essentials", "adv_only_"), ("full", "simple_only_")]
)
def test_mode_css_drops_the_rail_wrapper_of_a_hidden_part(mode, hidden):
    """A hidden rail or button-cluster part leaves no gap: its wrapper block
    goes too, in a rule of its own so a browser without ``:has()`` still
    hides the part."""
    css = ui_mode.mode_css(mode)
    wrapper = (
        ':is(.st-key-scanpath_rail, [class*="st-key-railbtn_"])'
        ' [data-testid="stLayoutWrapper"]'
        f':has(> [class*="st-key-{hidden}"]) {{ display: none !important; }}'
    )
    assert wrapper in css
    assert f'<style>[class*="st-key-{hidden}"] {{ display: none !important; }}' in css


def test_rail_mode_wrappers_keep_the_rail_spacing():
    from scanpath_studio.ui.styles import get_app_css

    css = " ".join(get_app_css().split())
    assert (
        '.st-key-scanpath_rail [class*="st-key-adv_only_"] > div:last-child, '
        '.st-key-scanpath_rail [class*="st-key-simple_only_"] > div:last-child '
        "{ margin-bottom: 0 !important; }"
    ) in css


HIGH_CONTRAST = "High contrast"


def _palette_colors(at: AppTest, name: str) -> dict:
    from scanpath_studio.figures import presets

    return {key: at.session_state[key] for key in presets.palette_state(name)}


def test_simple_palette_pick_keeps_the_tile_lit():
    at = _boot()
    at.button(key="viz_view_scanpath").click().run()
    at.button(key="viz_palette_high_contrast").click().run()
    assert not at.exception
    assert at.session_state["global_palette"] == HIGH_CONTRAST
    assert _lit_tiles(at) == ["scanpath"]
    # A layer edit customizes this scanpath.
    at.toggle(key=editor_key(at, "global_show_stimulus")).set_value(False).run()
    assert _lit_tiles(at) == ["custom"]


def test_simple_tile_keeps_the_palette():
    from scanpath_studio.figures import presets
    from scanpath_studio.ui import controls

    at = _boot()
    at.button(key="viz_view_scanpath").click().run()
    at.button(key="viz_palette_high_contrast").click().run()
    at.button(key="viz_view_heatmap").click().run()
    assert not at.exception
    assert at.session_state["global_show_heatmap"] is True
    assert at.session_state["global_palette"] == HIGH_CONTRAST
    wanted = presets.palette_state(HIGH_CONTRAST)
    assert {
        k: controls._palette_match_key(v)
        for k, v in _palette_colors(at, HIGH_CONTRAST).items()
    } == {k: controls._palette_match_key(v) for k, v in wanted.items()}
    assert _lit_tiles(at) == ["heatmap"]
    # It holds on the next run too, and through the replay tile.
    at.run()
    assert at.session_state["global_palette"] == HIGH_CONTRAST
    at.toggle(key=editor_key(at, "single_animate")).set_value(True).run()
    assert at.session_state["global_palette"] == HIGH_CONTRAST
    assert at.toggle(key=editor_key(at, "single_animate")).value
    assert _lit_tiles(at) == ["animation"]


def test_custom_marker_color_selects_custom():
    """A colour past every palette is shaped in Full, and counts."""
    at = _boot(menus=("fix",))
    at.button(key="viz_view_scanpath").click().run()
    # Straight after the view: the preset holds its write to the picker
    # (`write_through`), and a pick of the user's own still stands.
    at.color_picker(key=editor_key(at, "global_fixation_color")).pick("#123456").run()
    assert not at.exception
    assert at.session_state["global_palette"] == "Custom"
    assert _lit_tiles(at) == ["custom"]


def test_full_view_tiles_keep_the_selected_palette():
    at = _boot(mode="full")
    at.button(key="viz_palette_high_contrast").click().run()
    assert _lit_tiles(at) == ["scanpath"]
    at.button(key="viz_view_heatmap").click().run()
    assert at.session_state["global_palette"] == HIGH_CONTRAST
    assert _lit_tiles(at) == ["heatmap"]


def _subtab_labels(at: AppTest) -> list[str]:
    """The labels of the per-trial subtab bar (the one holding ``Share``)."""
    bar = next(bar for bar in at.get("tab_container") if bar.key == "single_subtab")
    return [tab.label for tab in bar.tabs]


def test_subtab_labels_for_simple():
    assert tabs.subtab_labels_for(simple=True, line_assignment=False) == [
        tabs.SUBTAB_EXPORT,
        tabs.SUBTAB_SHARE,
        tabs.SUBTAB_MORE,
    ]
    # Line assignment is Full-only, so the gate changes nothing here.
    assert tabs.subtab_labels_for(simple=True, line_assignment=True) == [
        tabs.SUBTAB_EXPORT,
        tabs.SUBTAB_SHARE,
        tabs.SUBTAB_MORE,
    ]


def test_subtab_labels_for_advanced():
    base = [tabs.SUBTAB_ANNOTATIONS, tabs.SUBTAB_STIMULUS, tabs.SUBTAB_COMPARISONS]
    ends = [tabs.SUBTAB_EXPORT, tabs.SUBTAB_SHARE]
    assert tabs.subtab_labels_for(simple=False, line_assignment=False) == base + ends
    assert tabs.subtab_labels_for(simple=False, line_assignment=True) == (
        base + [tabs.SUBTAB_LINE_ASSIGNMENT] + ends
    )


def test_simple_subtabs_render():
    at = _boot()
    assert _subtab_labels(at) == [
        tabs.SUBTAB_EXPORT,
        tabs.SUBTAB_SHARE,
        tabs.SUBTAB_MORE,
    ]
    assert at.session_state["single_subtab"] == tabs.SUBTAB_EXPORT


def test_switching_to_simple_from_a_hidden_subtab_falls_back():
    at = _boot(mode="full")
    at.session_state["single_subtab"] = tabs.SUBTAB_COMPARISONS
    at.run()
    assert not at.exception
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("essentials").run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "essentials"
    assert at.session_state["single_subtab"] == tabs.SUBTAB_EXPORT


def test_simple_export_has_no_bundle():
    at = _boot()
    at.run()
    assert not at.exception
    headings = [str(m.value) for m in at.markdown]
    assert any("Current figure" in h for h in headings)
    assert not any(e.label == "Export bundle" for e in at.expander)
    assert not [r for r in at.radio if r.label == "Trials to include"]


def test_advanced_export_keeps_the_bundle():
    at = _boot(mode="full")
    at.session_state["single_subtab"] = tabs.SUBTAB_EXPORT
    at.run()
    assert not at.exception
    assert any(e.label == "Export bundle" for e in at.expander)


def test_simple_more_subtab_lists_advanced_and_switches():
    at = _boot()
    at.session_state["single_subtab"] = tabs.SUBTAB_MORE
    at.run()
    assert not at.exception
    assert "Annotations" in at.button(key="more_subtabs_tool_0").label
    at.button(key="more_to_advanced_subtabs").click().run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "full"


def test_select_share_in_advanced_stays_on_share_in_simple():
    at = _boot(mode="full")
    at.session_state["single_subtab"] = tabs.SUBTAB_SHARE
    at.run()
    assert not at.exception
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("essentials").run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "essentials"
    assert at.session_state["single_subtab"] == tabs.SUBTAB_SHARE


def test_more_in_simple_falls_back_to_advanceds_first_subtab():
    at = _boot()
    at.session_state["single_subtab"] = tabs.SUBTAB_MORE
    at.run()
    assert not at.exception
    at.button(key="more_to_advanced_subtabs").click().run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "full"
    assert at.session_state["single_subtab"] == tabs.SUBTAB_ANNOTATIONS


# --- Opening on the replay, and the hidden-settings note ----------------------


def test_fresh_simple_session_opens_on_the_replay():
    at = _boot()
    assert at.session_state["single_animate"] is True
    assert at.toggle(key=editor_key(at, "single_animate")).value
    assert _lit_tiles(at) == ["animation"]
    assert at.session_state["_quick_view_selection"] == "scanpath"


def test_advanced_session_keeps_the_static_start():
    at = _boot(mode="full")
    assert at.session_state["single_animate"] is False


@pytest.mark.parametrize(
    ("query", "restored", "expected_set"),
    [
        ({}, False, True),
        ({"ui": "essentials"}, False, True),
        ({"trial_id": "t3"}, False, False),
        ({"ui": "essentials", "trial_id": "t3"}, False, False),
        ({}, True, False),
    ],
)
def test_simple_start_skips_links_and_restores(query, restored, expected_set):
    session = {sk.UI_MODE: "essentials"}
    ui_mode.seed_simple_start(session, query, restored=restored)
    assert ("single_animate" in session) is expected_set
    if expected_set:
        assert session["single_animate"] is True


def test_simple_start_keeps_a_value_the_session_already_holds():
    session = {sk.UI_MODE: "essentials", "single_animate": False}
    ui_mode.seed_simple_start(session, {}, restored=False)
    assert session["single_animate"] is False


def test_simple_start_runs_once_per_session():
    session = {sk.UI_MODE: "full"}
    ui_mode.seed_simple_start(session, {}, restored=False)
    assert "single_animate" not in session
    session[sk.UI_MODE] = "essentials"
    ui_mode.seed_simple_start(session, {}, restored=False)
    assert "single_animate" not in session


def test_switch_to_simple_mid_session_does_not_start_animation():
    at = _boot(mode="full")
    assert at.session_state["single_animate"] is False
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("essentials").run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "essentials"
    assert at.session_state["single_animate"] is False


@pytest.mark.parametrize(
    ("flags", "phrases"),
    [
        ({}, []),
        ({"narrowed": True}, ["a trial filter"]),
        ({"sorted_": True}, ["a sort order"]),
        ({"comparing": True}, ["Compare"]),
        ({"custom_view": True}, ["plot settings from Full"]),
        (
            {
                "custom_view": True,
                "comparing": True,
                "sorted_": True,
                "narrowed": True,
            },
            [
                "a trial filter",
                "a sort order",
                "Compare",
                "plot settings from Full",
            ],
        ),
    ],
)
def test_hidden_settings_reasons(flags, phrases):
    kwargs = {
        "narrowed": False,
        "sorted_": False,
        "comparing": False,
        "custom_view": False,
    }
    assert ui_mode.hidden_settings_reasons(**{**kwargs, **flags}) == phrases


def _notes(at: AppTest) -> list[str]:
    return [str(c.value) for c in at.caption if "from Full" in str(c.value)]


def test_a_plain_simple_session_shows_no_note():
    at = _boot()
    assert _notes(at) == []
    assert not [b for b in at.button if b.key == "hidden_note_to_advanced"]


def test_advanced_never_shows_the_note():
    at = _boot(mode="full")
    at.session_state["filter_participants"] = ["l7_183"]
    at.run()
    at.run()
    assert not at.exception
    assert _notes(at) == []


def _viz_keys(at: AppTest) -> dict:
    return {
        k: at.session_state[k]
        for k in at.session_state
        if k.startswith(("global_", "filter_"))
        and not (k == _FULL_ONLY_UPLOADER and at.session_state[k] is None)
    }


def test_shared_link_with_a_filter_shows_the_note():
    def boot(mode: str) -> AppTest:
        at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
        at.query_params["ui"] = mode
        at.query_params["show_raw_gaze"] = "1"
        pin_view(at, VIEW_SCANPATH)
        at.run()
        at.session_state["filter_participants"] = ["l7_183"]
        # The panel publishes the filter on one run, `app.main` applies it on
        # the next.
        at.run()
        at.run()
        assert not at.exception
        return at

    simple = boot("essentials")
    notes = _notes(simple)
    assert len(notes) == 1
    assert "a trial filter" in notes[0]
    assert "plot settings from Full" in notes[0]
    # The note describes; it changes nothing the figure is built from.
    assert _viz_keys(simple) == _viz_keys(boot("full"))


def test_simple_sort_order_shows_the_note():
    at = _boot()
    at.selectbox(key=editor_key(at, "single_trial_sort")).set_value("Trial ID").run()
    assert not at.exception
    assert any("a sort order" in n for n in _notes(at))
    at.selectbox(key=editor_key(at, "single_trial_sort")).set_value("Data order").run()
    assert not any("a sort order" in n for n in _notes(at))


def test_simple_compare_from_link_keeps_b_picker():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["ui"] = "essentials"
    at.query_params["compare"] = "l37_273:l37_273_2_2_1_Adv"
    pin_view(at, VIEW_SCANPATH)
    at.run()
    assert not at.exception
    assert at.session_state["single_compare_toggle"] is True
    assert "single_compare_trial" in at.session_state
    notes = _notes(at)
    assert len(notes) == 1 and "Compare" in notes[0]


def test_hidden_note_button_switches_to_advanced():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=120)
    at.query_params["ui"] = "essentials"
    at.query_params["show_raw_gaze"] = "1"
    pin_view(at, VIEW_SCANPATH)
    at.run()
    at.button(key="hidden_note_to_advanced").click().run()
    assert not at.exception
    assert at.session_state["ui_mode"] == "full"
    assert at.session_state["_ui_mode_chosen"] is True


def test_simple_hides_the_trial_summary_table_by_css():
    simple = ui_mode.mode_css("essentials")
    assert "st-key-adv_only_chips" in simple
    assert "st-key-adv_only_chips" not in ui_mode.mode_css("full")
    # The table is still built in Essentials, so a mode switch changes no element.
    at = _boot()
    assert not at.exception


def test_more_picker_describes_the_summary_table():
    lines = {title: line for _, title, line in ui_mode.MORE_IN_ADVANCED["picker"]}
    text = " ".join(lines).lower()
    assert "trial summary table" in text and "chips" not in text
    line = next(v for k, v in lines.items() if "summary" in k.lower())
    assert "condition" in line and "above the plot" in line


def test_simple_export_points_to_the_bundle_in_advanced():
    at = _boot()
    at.session_state["single_subtab"] = tabs.SUBTAB_EXPORT
    at.run()
    assert not at.exception
    assert any(b.key == "export_to_advanced" for b in at.button)
    at.button(key="export_to_advanced").click().run()
    assert next(e for e in at.expander if e.label == "Export bundle").proto.expanded
    assert not at.exception
    assert at.session_state["ui_mode"] == "full"
    assert at.session_state["_ui_mode_chosen"] is True
    assert at.session_state["single_subtab"] == tabs.SUBTAB_EXPORT


def test_advanced_export_has_no_pointer():
    at = _boot(mode="full")
    at.session_state["single_subtab"] = tabs.SUBTAB_EXPORT
    at.run()
    assert not at.exception
    assert not [b for b in at.button if b.key == "export_to_advanced"]


def test_cookie_follows_the_viewers_choice_not_the_session_mode():
    """A mode the app sets by itself (a tutorial needing Full) is not what
    the cookie remembers."""
    from unittest.mock import patch

    import streamlit as st

    state = {sk.UI_MODE: "full"}
    with patch.object(st, "session_state", state):
        assert ui_mode.cookie_mode() == "full"
        ui_mode._choose_mode("essentials")
        state[sk.UI_MODE] = "full"
        assert ui_mode.cookie_mode() == "essentials"


_PANEL_WIDGETS = (
    "checkbox",
    "toggle",
    "selectbox",
    "radio",
    "segmented_control",
    "pills",
    "multiselect",
    "number_input",
    "text_input",
)


def _move_off_current_value(widget, kind: str) -> bool:
    """Give `widget` a different valid value; False when it has none to give."""
    if kind in ("checkbox", "toggle"):
        widget.set_value(not widget.value)
        return True
    if kind in ("multiselect", "pills", "segmented_control") and isinstance(
        widget.value, (list, tuple)
    ):
        return _move_off_chosen_options(widget)
    if kind in ("selectbox", "radio", "segmented_control", "pills"):
        return _move_off_chosen_option(widget)
    if kind == "number_input":
        step = widget.step or 1
        value = widget.value if widget.value is not None else (widget.min or 0)
        upper = widget.max if widget.max is not None else value + step
        widget.set_value(value + step if value + step <= upper else value - step)
        return True
    if kind == "text_input":
        widget.set_value((widget.value or "") + "x")
        return True
    return False


def _move_off_chosen_options(widget) -> bool:
    """Change a multi-choice widget's selection; False when it has none to change."""
    # Choosing every option reveals whatever depends on one (PNG's options).
    chosen = list(widget.value)
    if any(o not in chosen for o in widget.options):
        widget.set_value(list(widget.options))
    elif chosen:
        widget.set_value(chosen[:-1])
    else:
        return False
    return True


def _move_off_chosen_option(widget) -> bool:
    """Pick another option of a single-choice widget; False when there is none."""
    # By position: `options` are the shown labels, `value` the raw value,
    # and a format function makes them differ.
    current = getattr(widget, "index", None)
    others = [o for i, o in enumerate(widget.options) if i != current]
    if current is None:
        others = [o for o in widget.options if o != widget.value]
    if not others:
        return False
    widget.set_value(others[-1])
    return True


def test_a_trip_through_essentials_keeps_every_export_choice():
    """The bulk-export panel's choices survive Full → Essentials → Full.

    Change each available control, including those revealed by other choices,
    before leaving the panel."""
    from tests.conftest import editor_owners

    prefix = "bulk_export"
    at = _boot(mode="full")
    at.session_state["single_subtab"] = tabs.SUBTAB_EXPORT
    at.run()
    assert not at.exception, at.exception
    moved: list[str] = []
    # A choice can reveal more controls (a PNG format, its options), so keep
    # moving whatever is newly drawn until nothing new appears.
    for _ in range(4):
        fresh = []
        owners = editor_owners(at)
        for kind in _PANEL_WIDGETS:
            for widget in getattr(at, kind):
                key = owners.get(widget.key, "")
                if (
                    key.startswith(prefix)
                    and key not in moved
                    and not widget.disabled
                    and _move_off_current_value(widget, kind)
                ):
                    fresh.append(key)
        if not fresh:
            break
        moved += fresh
        at.run()
        assert not at.exception, at.exception
    assert len(moved) >= 5, f"too few export controls found to test: {moved}"
    before = {key: at.session_state[key] for key in moved if key in at.session_state}

    at.segmented_control(key=editor_key(at, SWITCH)).set_value("essentials").run()
    assert not at.exception, at.exception
    at.segmented_control(key=editor_key(at, SWITCH)).set_value("full").run()
    at.session_state["single_subtab"] = tabs.SUBTAB_EXPORT
    at.run()
    assert not at.exception, at.exception
    lost = {
        key: (value, at.session_state[key] if key in at.session_state else "<gone>")
        for key, value in before.items()
        if key not in at.session_state or at.session_state[key] != value
    }
    assert not lost, f"export choices reset by a trip through Essentials: {lost}"
