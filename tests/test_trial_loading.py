"""What a slow connection shows: a trial change's card over the figure, the
guide card clipped until its stylesheet applies, and a compressed WebSocket.

The card is drawn by the page itself (the page script `trial_loading.js`), so
``AppTest``, which runs no frontend, sees only its wiring; the browser smoke test
(`tests/test_browser_smoke.py`) clicks ▶ and watches it come and go.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from scanpath_studio.ui import loading, page_scripts, tabs, tour, trial_picker
from scanpath_studio.ui.styles import get_app_css

ROOT = Path(__file__).resolve().parents[1]


def _config() -> dict:
    return loading.trial_loading_config()


def test_the_page_installs_the_card_with_the_servers_config():
    # That every view draws the carrier that installs it is checked on the
    # running app in test_app.py
    # (`test_every_view_installs_every_page_script_from_one_carrier`).
    (script,) = [s for s in page_scripts.always_on() if s.id == "sps-trial-loading"]
    assert f"var cfg = {json.dumps(_config())};" in script.body


def test_the_card_waits_the_delay_every_card_waits():
    assert _config()["delayMs"] == round(loading.DELAY_S * 1000)


def test_the_card_is_the_one_every_other_card_draws():
    card = _config()["card"]
    assert 'class="sps-card-head"' in card and 'class="sps-ring"' in card
    assert f"{loading.TRIAL_LOADING_TITLE}…" in card
    # Its live region says it once, for a screen reader.
    assert 'role="status"' in card
    assert "sps-bar-indeterminate" in card


def test_the_card_is_raised_by_the_trial_controls_and_nothing_else():
    config = _config()
    assert config["steps"] == list(loading.TRIAL_STEP_KEYS)
    assert config["pickers"] == list(loading.TRIAL_PICKER_KEYS)
    assert config["stage"] == loading.PLOT_STAGE_SELECTOR == ".st-key-tour_grp_plot"
    assert trial_picker.COMPARE_TRIAL_KEY in loading.TRIAL_PICKER_KEYS


@pytest.mark.timeout(180)
def test_the_keys_the_card_listens_on_are_the_trial_controls_keys():
    """A's and B's ◀ ▶ and pickers, read off the running app with a comparison
    open: a control that moved to another key would change the trial without
    the card."""
    from streamlit.testing.v1 import AppTest

    from tests.conftest import APP_SCRIPT, editor_key, keys_around

    at = AppTest.from_file(APP_SCRIPT, default_timeout=150)
    at.session_state["tour_seen"] = True
    at.session_state["single_compare_toggle"] = True
    at.run()
    assert not at.exception, at.exception
    assert set(loading.TRIAL_STEP_KEYS) <= {b.key for b in at.button}
    for key in loading.TRIAL_PICKER_KEYS:
        control = at.selectbox(key=editor_key(at, key))
        assert key in keys_around(at, control.key)
    slider = at.select_slider(key=editor_key(at, "single_trial_id", "__slider"))
    assert slider.options[0] == "1/36"
    assert slider.options[1].startswith("2/36") and "·" in slider.options[1]
    other = at.select_slider(
        key=editor_key(at, trial_picker.COMPARE_TRIAL_KEY, "__slider")
    )
    assert other.options[1] == "2/36"
    assert "·" in other.options[0]
    assert set(loading.TRIAL_SLIDER_KEYS) <= set(keys_around(at, slider.key))


def test_a_figure_tells_the_page_when_it_has_drawn():
    html, _ = tabs._true_scale_html(
        '<div id="truescale-k"></div>',
        key="k",
        width=100,
        height=50,
        max_height=None,
        zoomable=True,
    )
    assert f'"{loading.PLOT_DRAWN_EVENT}"' in html
    assert "detail: window.frameElement" in html
    # After its first draw, where the placeholder goes.
    drop = html.index("function dropSkeleton()")
    assert html.index("gd._fullLayout", drop) < html.index(
        loading.PLOT_DRAWN_EVENT, drop
    )
    assert _config()["drawnEvent"] == loading.PLOT_DRAWN_EVENT


def test_the_card_is_styled_like_the_others_and_moves_for_no_one():
    css = get_app_css()
    rule = re.search(r"\.sps-trial-loading \{([^}]*)\}", css)
    assert rule is not None
    body = rule.group(1)
    assert "position: fixed" in body
    assert "pointer-events: none" in body
    # Nothing shows until the delay set where it is drawn has passed.
    assert "opacity: 0" in body
    assert "sps-trial-in" in body
    block = css[css.index("@media (prefers-reduced-motion: reduce)") :]
    assert ".sps-trial-loading::before" in block[: block.index("\n    }\n")]


def test_every_guide_card_is_clipped_until_its_stylesheet_applies(monkeypatch):
    calls = []
    monkeypatch.setattr(
        tour.st, "container", lambda **kwargs: calls.append(kwargs) or SimpleNamespace()
    )
    tour._guide_card()
    assert calls == [{"key": "tour_card", "height": 1, "border": False}]
    # That the sample replay, a task guide and the setup guide each draw their
    # card in it is checked on each guide in test_tour.py
    # (`TestEveryGuideCardFolds`).
    # The stylesheet that pins the card gives it its height back, and its slot.
    card_rule = tour._CARD_CSS[tour._CARD_CSS.index(".st-key-tour_card {") :]
    card_rule = card_rule[: card_rule.index("}")]
    for declaration in (
        "height: auto !important",
        "max-height: none !important",
        "overflow: visible !important",
    ):
        assert declaration in card_rule
    assert '[data-testid="stLayoutWrapper"]:has(> .st-key-tour_card)' in tour._CARD_CSS


def test_the_hosted_app_compresses_its_websocket():
    server = tomllib.loads(
        (ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    )["server"]
    assert server["enableWebsocketCompression"] is True


def test_the_page_holds_a_figure_until_its_next_one_draws():
    (script,) = [s for s in page_scripts.always_on() if s.id == "sps-figure-hold"]
    config = loading.figure_hold_config()
    assert f"var cfg = {json.dumps(config)};" in script.body
    # The stage the trial card covers, the event a drawn figure sends, and
    # the delay every card waits before it dims.
    assert config == {
        "stage": loading.PLOT_STAGE_SELECTOR,
        "drawnEvent": loading.PLOT_DRAWN_EVENT,
        "delayMs": round(loading.DELAY_S * 1000),
    }


def test_the_held_figure_and_the_info_row_take_no_clicks_and_dim_once():
    css = get_app_css()
    rule = re.search(r"\.sps-figure-hold \{([^}]*)\}", css)
    assert rule is not None
    assert "position: fixed" in rule.group(1)
    assert "pointer-events: none" in rule.group(1)
    # A trial change's card already dims the figure; the held copy's veil
    # stands down while it is up.
    assert (
        "html[data-sps-trial-loading] .sps-figure-hold { --sps-hold-veil: 0; }" in css
    )
    chips = re.search(
        r"html\[data-sps-trial-loading\] \.st-key-tour_grp_chips \{([^}]*)\}", css
    )
    assert chips is not None
    assert "var(--sps-trial-delay" in chips.group(1)
