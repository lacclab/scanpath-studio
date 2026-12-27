"""The branded theme applies regardless of launch directory.

Streamlit only auto-loads ``.streamlit/config.toml`` relative to the launch
directory, so ``python -m scanpath_studio`` from outside ``app/`` misses it and
falls back to the default red accent. ``cli.launch_app`` injects the theme as
``--theme.*`` flags instead; these tests pin that behaviour and guard against the
CLI-flag values drifting from the bundled config file.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import streamlit.config as st_config
import streamlit.web.cli as st_cli

from scanpath_studio import cli
from scanpath_studio.ui.styles import APP_THEME, APP_THEME_DARK, get_app_css

_CONFIG_TOML = Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml"


def test_config_toml_matches_theme_constants():
    """The bundled config file and the Python source of truth stay in sync."""
    theme = tomllib.loads(_CONFIG_TOML.read_text(encoding="utf-8"))["theme"]
    dark = theme.pop("dark", {})
    assert theme == APP_THEME
    assert dark == APP_THEME_DARK


def test_app_css_page_background_matches_theme_constants():
    """The opaque page-background token mirrors both theme backgrounds.

    The sticky header bars (✏️ Edit dataset, the add-dataset wizard) must be
    opaque in whichever theme is active. Streamlit exposes no CSS variable for
    that on the main page — ``var(--background-color, #fff)`` names one that
    does not exist, so its fallback would paint a white strip in dark mode —
    so ``styles.py`` resolves it with ``light-dark()`` against the ``color-scheme``
    Streamlit sets on ``.stApp``. CSS can't import Python, so pin the two colours
    here to keep the sticky bars consistent with the page."""
    css = get_app_css()
    light, dark = APP_THEME["backgroundColor"], APP_THEME_DARK["backgroundColor"]
    assert f"--sps-page-bg: light-dark({light}, {dark});" in css
    assert "var(--background-color" not in css
    bar_rule = css.split(".st-key-wiz_sticky_bar {", 1)[1].split("}", 1)[0]
    assert "background: var(--sps-page-bg);" in bar_rule


def test_theme_flags_are_valid_config_options():
    """Every injected ``--theme.*`` flag names a real Streamlit config option."""
    st_config.get_config_options()
    valid = set(st_config._config_options_template)
    for flag in cli._theme_cli_flags():
        name = flag[len("--") :].split("=", 1)[0]
        assert name in valid, f"{name} is not a Streamlit config option"


def _run_launch(monkeypatch, extra_args):
    """Invoke ``launch_app`` with Streamlit stubbed out; return the built argv."""
    seen: dict[str, list[str]] = {}

    def fake_main():
        seen["argv"] = list(cli.sys.argv)
        return 0

    monkeypatch.setattr(st_cli, "main", fake_main)
    monkeypatch.setattr(cli.sys, "exit", lambda *a, **k: None)
    cli.launch_app(extra_args)
    return seen["argv"]


def test_launch_app_injects_branded_theme(monkeypatch):
    argv = _run_launch(monkeypatch, [])
    assert argv[:2] == ["streamlit", "run"]
    assert "--theme.primaryColor=#1f77b4" in argv
    assert "--theme.dark.primaryColor=#5aa9e6" in argv
    assert "--theme.base=light" in argv


def test_launch_app_forwards_extra_args_after_theme(monkeypatch):
    argv = _run_launch(monkeypatch, ["--server.port", "8502"])
    assert "--theme.primaryColor=#1f77b4" in argv
    # User flags still reach Streamlit, and come after the injected theme.
    assert argv[-2:] == ["--server.port", "8502"]


def test_launch_app_respects_user_theme_override(monkeypatch):
    argv = _run_launch(monkeypatch, ["--theme.primaryColor=#ff0000"])
    # When the caller sets their own theme, the branded flags are NOT injected.
    assert "--theme.primaryColor=#1f77b4" not in argv
    assert "--theme.primaryColor=#ff0000" in argv


# --- The upload cap travels with the launch, like the theme -------------------
# Same failure mode, different setting: `.streamlit/config.toml` is resolved
# against the launch directory, so a pip-installed `scanpath-studio` started
# from anywhere else would fall back to Streamlit's 200 MB default and reject
# any table over it — a normal size for a real fixation report.


def test_config_toml_matches_the_upload_cap_constant():
    from scanpath_studio.shared.constants import UPLOAD_MAX_SIZE_MB

    server = tomllib.loads(_CONFIG_TOML.read_text(encoding="utf-8"))["server"]
    assert server["maxUploadSize"] == UPLOAD_MAX_SIZE_MB


def test_the_cap_is_well_above_streamlits_default():
    """The point of the setting: 200 MB is Streamlit's default, not a choice."""
    from scanpath_studio.shared.constants import UPLOAD_MAX_SIZE_MB

    assert UPLOAD_MAX_SIZE_MB >= 1000, "an eye-tracking export routinely exceeds 1 GB"


def test_max_upload_flag_is_a_valid_config_option():
    st_config.get_config_options()
    valid = set(st_config._config_options_template)
    for flag in cli._max_upload_cli_flags([]):
        name = flag[len("--") :].split("=", 1)[0]
        assert name in valid, f"{name} is not a Streamlit config option"


def test_launch_app_injects_the_upload_cap(monkeypatch):
    from scanpath_studio.shared.constants import UPLOAD_MAX_SIZE_MB

    argv = _run_launch(monkeypatch, [])
    assert f"--server.maxUploadSize={UPLOAD_MAX_SIZE_MB}" in argv


def test_launch_app_respects_a_user_upload_cap_override(monkeypatch):
    argv = _run_launch(monkeypatch, ["--server.maxUploadSize=300"])
    assert "--server.maxUploadSize=5000" not in argv
    assert "--server.maxUploadSize=300" in argv


def test_wordmark_has_a_transparent_dark_variant():
    """No light tile behind the wordmark in dark mode.

    Both images are transparent at the corners, and the dark variant is swapped
    in by CSS that follows the theme (``light-dark()``), with the OS preference
    as the fallback."""
    from PIL import Image

    from scanpath_studio.ui import app as app_mod

    for path in (app_mod.LOGO_PATH, app_mod.LOGO_DARK_PATH):
        with Image.open(path) as im:
            rgba = im.convert("RGBA")
            assert rgba.getpixel((0, 0))[3] == 0, path.name
            assert rgba.getpixel((rgba.width - 1, rgba.height - 1))[3] == 0
    css = app_mod._logo_theme_css()
    assert "light-dark(url(data:image/png" in css
    assert "prefers-color-scheme: dark" in css


# --- The hosted demo's cache budget --------------------------------------------
# Streamlit reads this value only when the server starts, and AppTest never
# starts one, so an invalid value would first show as Streamlit Cloud failing
# to boot.


def test_cache_data_budget_is_a_value_streamlit_accepts():
    from streamlit.byte_util import config_max_cache_data_size_to_bytes

    server = tomllib.loads(_CONFIG_TOML.read_text(encoding="utf-8"))["server"]
    budget = config_max_cache_data_size_to_bytes(server["maxCacheDataSize"])
    assert budget == 1024**3


def _contrast(fg: str, bg: str) -> float:
    """WCAG 2 contrast ratio of two ``#rrggbb`` colours."""

    def luminance(hex_color: str) -> float:
        channels = [int(hex_color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [
            c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            for c in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    high, low = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def _light_dark(css: str, selector_end: str, prop: str) -> tuple[str, str]:
    """The two colours of ``prop: light-dark(a, b)`` in the rule whose
    selector ends with ``selector_end``."""
    body = css.split(selector_end + " {", 1)[1].split("}", 1)[0]
    match = re.search(prop + r": light-dark\((#[0-9a-f]{6}), (#[0-9a-f]{6})\)", body)
    assert match, body
    return match.group(1), match.group(2)


def test_primary_button_labels_read_on_each_themes_primary():
    """A primary button's label reaches WCAG AA (4.5:1) on that theme's
    primary: white on the light theme's blue, the page's dark ink on the dark
    theme's lighter one."""
    css = get_app_css()
    light, dark = _light_dark(
        css,
        '[kind^="primary"]:not(:disabled, [disabled])\n'
        '        :is(p, span, [data-testid="stIconMaterial"])',
        "color",
    )
    # A disabled button keeps Streamlit's faded label: a colour set on the
    # label would match the page behind its transparent background.
    assert '[kind^="primary"] :is(' not in css
    assert _contrast(light, APP_THEME["primaryColor"]) >= 4.5
    assert _contrast(dark, APP_THEME_DARK["primaryColor"]) >= 4.5


def test_accent_text_reads_on_each_themes_page():
    """The accent colours text (tabs, links, the Data page's tables), so it
    reaches 4.5:1 on each theme's page: each theme's own primary."""
    css = get_app_css()
    match = re.search(
        r"--sps-accent: light-dark\((#[0-9a-f]{6}), (#[0-9a-f]{6})\)", css
    )
    assert match
    light, dark = match.groups()
    assert (light, dark) == (APP_THEME["primaryColor"], APP_THEME_DARK["primaryColor"])
    assert _contrast(light, APP_THEME["backgroundColor"]) >= 4.5
    assert _contrast(dark, APP_THEME_DARK["backgroundColor"]) >= 4.5


def test_keyboard_focus_in_the_header_has_a_ring():
    """A focused nav link looks like the current page unless it gets a ring."""
    css = get_app_css()
    rule = css.split('[data-testid="stTopNavLink"]:focus-visible', 1)[1]
    body = rule.split("{", 1)[1].split("}", 1)[0]
    assert "outline: 2px solid" in body
