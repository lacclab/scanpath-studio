"""A hand-edited share link must never crash the app.

Figure options outside their hard limits are skipped. Other bounded widgets clamp values on the way in
(`settings_kinds.BOUNDS`), every colour param is read as ``#rrggbb`` or
dropped with the "Ignored the link's invalid …" notice (`_parse_hex_color`), and
every param whose control offers a closed set of options is checked against
that set (its `settings_kinds.Choice`, the recovery cache's rule too). Without
a bound, ``?raw_gaze_opacity=5`` would crash the slider; read as any string,
``?fixation_index_font_color=zzz`` would crash Plotly inside the figure builder. This boots
the real app with garbage in *every* such param at once, so a param added later
without a bound or a validator fails here by name.
"""

from __future__ import annotations

import pytest

from scanpath_studio.shared.session_keys import FIXATION_FLAG_TAGS, HIGHLIGHT_TAGS
from tests.conftest import APP_SCRIPT, editor_owners

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest


def _bounded_params() -> dict[str, tuple[str, tuple]]:
    """``url param → (session key, (lo, hi))`` for every clamped deep-link param."""
    from scanpath_studio.figures.settings_kinds import BOUNDS, LINK_PARAMS

    return {
        url_key: (state_key, BOUNDS[state_key])
        for url_key, state_key in LINK_PARAMS.items()
        if state_key in BOUNDS
    }


def _checked_keys() -> set[str]:
    """The session keys whose value is checked against what the control
    offers: a closed choice, or a setting with a check of its own."""
    from scanpath_studio.figures.settings_kinds import SETTINGS, Choice, Custom

    return {
        key
        for key, setting in SETTINGS.items()
        if isinstance(setting, Choice)
        or (isinstance(setting, Custom) and setting.check is not None)
    }


def _boot(params: dict[str, str]):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    for key, value in params.items():
        at.query_params[key] = value
    at.run()
    return at


def test_every_bounded_param_is_a_known_widget_bound():
    """Raw gaze's two sliders, marker size and opacity, are bounded on the link."""
    params = _bounded_params()
    assert params["raw_gaze_marker_size"][1] == (1.0, 12.0)
    assert params["raw_gaze_opacity"][1] == (0.1, 1.0)


@pytest.mark.parametrize("side", ["above", "below"])
def test_the_link_rejects_invalid_figure_options_and_clamps_other_controls(side):
    params = _bounded_params()
    query = {}
    for url_key, (_state, (lo, hi)) in params.items():
        span = abs(hi - lo) or 1
        value = hi + 10 * span if side == "above" else lo - 10 * span
        ranged = url_key.endswith("_range")
        query[url_key] = f"{value},{value}" if ranged else f"{value}"
    # The source it names, as every Share link does: a link's canvas and font
    # are held against the source snap only for that source.
    query["source"] = "demo"
    at = _boot(query)

    assert not at.exception, [e.message for e in at.exception]
    warnings = [w.value for w in at.warning]
    defaults = _boot({"source": "demo"})
    for url_key, (state_key, (lo, hi)) in params.items():
        if f"Ignored the link's invalid {url_key}={query[url_key]}." in warnings:
            if state_key in defaults.session_state:
                assert at.session_state[state_key] == defaults.session_state[state_key]
            else:
                assert state_key not in at.session_state
            continue
        got = at.session_state[state_key]
        want = hi if side == "above" else lo
        assert tuple(got) == (want, want) if isinstance(got, tuple) else got == want, (
            url_key,
            got,
        )


def test_garbage_colours_are_dropped_with_a_warning():
    from scanpath_studio.figures.settings_kinds import LINK_PARAMS, SETTINGS, Color

    colours = [p for p, key in LINK_PARAMS.items() if isinstance(SETTINGS[key], Color)]
    at = _boot(dict.fromkeys(colours, "zzz"))

    assert not at.exception, [e.message for e in at.exception]
    warned = " ".join(w.value for w in at.warning)
    for param in colours:
        assert f"invalid {param}=zzz" in warned, param
        state_key = LINK_PARAMS[param]
        if state_key in at.session_state:
            assert at.session_state[state_key] != "zzz", param


_ANY_TAG = {FIXATION_FLAG_TAGS, HIGHLIGHT_TAGS}


def _choice_params() -> dict[str, str]:
    """``url param → session key`` for every link param whose control offers a
    closed set of options (`_checked_keys`). A param of a
    feature this build has off is ignored silently, by design, so it is left
    out, and so is a list of tags, which takes any text."""
    from scanpath_studio.figures.settings_kinds import LINK_PARAMS
    from scanpath_studio.figures.view_links import GATED_URL_PARAMS

    checked = _checked_keys()
    return {
        url_key: state_key
        for url_key, state_key in LINK_PARAMS.items()
        if state_key in checked - _ANY_TAG
        and (url_key not in GATED_URL_PARAMS or GATED_URL_PARAMS[url_key]())
    }


def test_garbage_choices_are_dropped_with_a_warning():
    """A value a control does not offer is reported and dropped, as a colour
    is — not stored for the widget to reset silently."""
    params = _choice_params()
    assert len(params) > 30
    at = _boot({param: "zzz-not-an-option" for param in params})

    assert not at.exception, [e.message for e in at.exception]
    warned = " ".join(w.value for w in at.warning)
    for param, state_key in params.items():
        assert f"invalid {param}=zzz-not-an-option" in warned, param
        if state_key in at.session_state:
            assert at.session_state[state_key] != "zzz-not-an-option", param


def test_a_valid_colour_still_lands():
    at = _boot({"fixation_index_font_color": "#123456", "raw_gaze_color": " #ABCDEF "})

    assert not at.exception
    assert at.session_state["global_fixation_index_font_color"] == "#123456"
    assert at.session_state["global_raw_gaze_color"] == "#ABCDEF"


def test_a_non_finite_or_garbage_link_opens_the_app_with_notices():
    """``1e309`` overflows to infinity; it and the rest are reported, never drawn.

    Before, ``marker_size_range=1,1e309`` raised ``OverflowError`` out of the
    reader and replaced the whole page with the crash note on every reload.
    """
    title = "x" * 20_000
    at = _boot(
        {
            "source": "demo",
            "marker_size_range": "1,1e309",
            "marker_duration_range": "1,1e309",
            "fixation_opacity": "NaN",
            "saccade_width": "inf",
            "canvas_width": "1e309",
            "show_heatmap": "maybe",
            "redact_text": "-1",
            "show_fixations": "maybe",
            "title_pattern": title,
        }
    )

    assert not at.exception, [e.message for e in at.exception]
    warned = [w.value for w in at.warning]
    for shown in (
        "marker_size_range=1,1e309",
        "marker_duration_range=1,1e309",
        "fixation_opacity=NaN",
        "saccade_width=inf",
        "canvas_width=1e309",
        "show_heatmap=maybe",
        "redact_text=-1",
        "show_fixations=maybe",
    ):
        assert any(f"Ignored the link's invalid {shown}." in w for w in warned), (
            shown,
            warned,
        )
    # The notice echoes the start of an overlong value, not all of it.
    (long_notice,) = [w for w in warned if "title_pattern=" in w]
    assert "(20,000 characters)" in long_notice
    assert len(long_notice) < 200
    # None of them reached session state; the controls kept their defaults.
    assert at.session_state["global_title_pattern"] != title
    assert at.session_state["global_marker_size_range"] != (1, float("inf"))
    assert at.session_state["global_show_heatmap"] is False
    assert at.session_state["global_redact_text"] is False
    # The scanpath still drew.
    assert at.session_state["global_show_fixations"] is True


def test_an_out_of_range_number_is_clamped_with_a_notice():
    at = _boot({"source": "demo", "marker_size_range": "-5,10"})

    assert not at.exception, [e.message for e in at.exception]
    assert at.session_state["global_marker_size_range"] == (4, 10)
    assert [w.value for w in at.warning] == [
        "The link's marker_size_range=-5,10 is outside the control's range; used 4,10."
    ]


def test_v2_warnings_name_the_option_in_the_url():
    at = _boot(
        {
            "source": "demo",
            "v": "2",
            "fixation_snap_position": "999",
            "autoplay": "maybe",
        }
    )
    assert not at.exception, [e.message for e in at.exception]
    warnings = [w.value for w in at.warning]
    assert any("fixation_snap_position=999" in text for text in warnings)
    assert any("autoplay=maybe" in text for text in warnings)


class TestTheParsers:
    @pytest.mark.parametrize(
        "raw", ["1", "true", "TRUE", "Yes", "on", " On ", "0", "false", "No", "OFF"]
    )
    def test_a_real_on_off_spelling_reads(self, raw):
        from scanpath_studio.figures.settings_kinds import coerce_bool

        assert coerce_bool(raw) is (raw.strip().lower() in {"1", "true", "yes", "on"})

    @pytest.mark.parametrize("raw", ["maybe", "-1", "2", "", "y", "enabled"])
    def test_anything_else_raises(self, raw):
        from scanpath_studio.figures.settings_kinds import coerce_bool

        with pytest.raises(ValueError, match="not an on/off value"):
            coerce_bool(raw)

    def test_share_writes_only_spellings_the_reader_accepts(self):
        from scanpath_studio.figures.settings_kinds import coerce_bool

        assert coerce_bool("1") is True
        assert coerce_bool("0") is False

    @pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "1e309", "x"])
    def test_numbers_must_be_finite(self, raw):
        from scanpath_studio.figures.settings_kinds import (
            _parse_finite_float,
            _parse_float_range,
            _parse_int,
            _parse_int_range,
        )

        for parse in (_parse_finite_float, _parse_int):
            with pytest.raises(
                ValueError,
                match="not a finite number|could not convert string to float",
            ):
                parse(raw)
        for parse in (_parse_int_range, _parse_float_range):
            with pytest.raises(
                ValueError,
                match="not a finite number|could not convert string to float",
            ):
                parse(f"1,{raw}")

    def test_whole_numbers_and_pairs_still_read(self):
        from scanpath_studio.figures.settings_kinds import (
            _parse_float_range,
            _parse_int,
            _parse_int_range,
        )

        assert _parse_int("12") == 12
        assert _parse_int("12.0") == 12
        with pytest.raises(ValueError, match="not a whole number"):
            _parse_int("12.5")
        assert _parse_int_range("20,5") == (5, 20)
        assert _parse_float_range("0.5,-1") == (-1.0, 0.5)
        with pytest.raises(ValueError, match="not a lo,hi pair"):
            _parse_int_range("1,2,3")

    def test_figure_text_is_capped(self):
        from scanpath_studio.figures.settings_kinds import (
            _MAX_LINK_TEXT_CHARS,
            _parse_figure_text,
        )

        fits = "a" * _MAX_LINK_TEXT_CHARS
        assert _parse_figure_text(fits) == fits
        assert _parse_figure_text("<b>{trial_id}</b>") == "{trial_id}"
        with pytest.raises(
            ValueError, match=f"longer than {_MAX_LINK_TEXT_CHARS} characters"
        ):
            _parse_figure_text(fits + "a")


_COLORSCALE_PICKER = "the colour-scale picker draws on a `<key>_pick` key"
_LEGEND_OFF = "drawn only while that legend is shown"

#: Checked menus the test's runs do not draw, each with why.
_NO_EXTRAS = "drawn only while Compare has a scanpath C or D, which this app has not"
_MENUS_NOT_DRAWN_HERE: dict[str, str] = {
    "global_fixation_colorscale": _COLORSCALE_PICKER,
    "global_heatmap_colorscale": _COLORSCALE_PICKER,
    "cmp0_heatmap_colorscale": _COLORSCALE_PICKER,
    "cmp1_heatmap_colorscale": _COLORSCALE_PICKER,
    "cmp2_heatmap_colorscale": _COLORSCALE_PICKER,
    "cmp3_heatmap_colorscale": _COLORSCALE_PICKER,
    "cmp2_saccade_style": _NO_EXTRAS,
    "cmp3_saccade_style": _NO_EXTRAS,
    "cmp2_saccade_types": _NO_EXTRAS,
    "cmp2_fixclass_short_mode": _NO_EXTRAS,
    "cmp2_fixclass_long_mode": _NO_EXTRAS,
    "cmp2_fixclass_blink_mode": _NO_EXTRAS,
    "cmp2_fixclass_oob_mode": _NO_EXTRAS,
    "cmp2_fixclass_flagged_mode": _NO_EXTRAS,
    "cmp2_fixclass_tagged_mode": _NO_EXTRAS,
    "cmp3_saccade_types": _NO_EXTRAS,
    "cmp3_fixclass_short_mode": _NO_EXTRAS,
    "cmp3_fixclass_long_mode": _NO_EXTRAS,
    "cmp3_fixclass_blink_mode": _NO_EXTRAS,
    "cmp3_fixclass_oob_mode": _NO_EXTRAS,
    "cmp3_fixclass_flagged_mode": _NO_EXTRAS,
    "cmp3_fixclass_tagged_mode": _NO_EXTRAS,
    "global_palette": "the palette is a row of tiles (buttons), not a menu",
    "global_marker_size_scale": "its control writes the key from a callback",
    "global_highlight_tags": "drawn only while the tagged words are highlighted",
    "global_highlight_style": "drawn only while a highlight column is on",
    "export_figure_width_unit": "the Export subtab's print size",
    "single_data_panel": "drawn only while the data panel is open",
    "single_eye": "drawn only for data recorded with both eyes",
    "global_legend_colors_size": _LEGEND_OFF,
    "global_legend_compare_size": _LEGEND_OFF,
    "global_legend_highlight_arrangement": _LEGEND_OFF,
    "global_legend_highlight_position": _LEGEND_OFF,
    "global_legend_highlight_size": _LEGEND_OFF,
    "global_legend_saccades_arrangement": _LEGEND_OFF,
    "global_legend_saccades_position": _LEGEND_OFF,
    "global_legend_saccades_size": _LEGEND_OFF,
    "global_legend_size_key_size": _LEGEND_OFF,
    "global_saccade_source": "drawn only for fixations that carry recorded saccades",
}


def _record_menu_options(monkeypatch, drawn: dict[str, list]) -> None:
    """Patch every menu widget to add the options it draws to `drawn`, by key."""
    from functools import partial

    import streamlit
    from streamlit.delta_generator import DeltaGenerator

    menus = ("selectbox", "radio", "segmented_control", "pills", "multiselect")
    for name in (*menus, "select_slider"):
        real = getattr(DeltaGenerator, name)

        def recording(self, label, options=(), *args, _real=real, **kwargs):
            if (key := kwargs.get("key")) is not None:
                drawn.setdefault(key, []).extend(options)
            return _real(self, label, options, *args, **kwargs)

        # A container's `col.selectbox` and the module's `st.selectbox`,
        # which is bound to the main container when Streamlit is imported.
        monkeypatch.setattr(DeltaGenerator, name, recording)
        monkeypatch.setattr(streamlit, name, partial(recording, streamlit._main))


def _note_offered(at, drawn: dict[str, list], checked, offered: dict[str, list]):
    """Add the options each checked setting's menu drew in `at` to `offered`."""
    owners = editor_owners(at)
    for widget, options in drawn.items():
        key = owners.get(widget, widget)
        if key in checked:
            seen = offered.setdefault(key, [])
            seen.extend(option for option in options if option not in seen)


def _reads_back(parse, value) -> bool:
    """Whether a link reader returns `value` unchanged."""
    try:
        return parse(value) == value
    except ValueError:  # the link reader's "not one of the options"
        return False


def _refused_menu_values(offered: dict[str, list]) -> dict[str, list]:
    """The offered values a link would not read back, by setting."""
    from functools import partial

    from scanpath_studio.figures.settings_kinds import sanitize_session_value

    refused = {}
    for key, options in offered.items():
        parse = partial(sanitize_session_value, key)
        values = (
            [[option] for option in options]
            if key.endswith("_saccade_types") or key in _ANY_TAG
            else options
        )
        dropped = [value for value in values if not _reads_back(parse, value)]
        if dropped:
            refused[key] = dropped
    return refused


@pytest.mark.timeout(300)
def test_every_value_a_menu_offers_survives_a_link(monkeypatch):
    """The other side of the garbage check: a link reads back every value the
    rail's menus offer, as they offer it. A choice check narrower than its menu
    would drop a real choice from every link that carries it."""
    from streamlit.testing.v1 import AppTest

    checked = _checked_keys()
    offered: dict[str, list] = {}
    drawn: dict[str, list] = {}
    _record_menu_options(monkeypatch, drawn)
    for state in ({}, {"single_compare_toggle": True}, {"single_animate": True}):
        drawn.clear()
        at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
        for key in (
            "plot_menu_fix",
            "plot_menu_sac",
            "plot_menu_stim",
            "plot_menu_heatmap",
            "plot_menu_rawgaze",
            "plot_menu_boxes",
            "plot_menu_labels",
            "plot_menu_legends",
            "global_show_heatmap",
            "global_show_raw_gaze",
            "global_show_fixation_index",
        ):
            at.session_state[key] = True
        for key, value in state.items():
            at.session_state[key] = value
        at.run()
        assert not at.exception, at.exception
        _note_offered(at, drawn, checked, offered)
    unseen = checked - set(offered)
    assert unseen == set(_MENUS_NOT_DRAWN_HERE), (
        "every checked menu is drawn here or listed in _MENUS_NOT_DRAWN_HERE "
        f"with why: newly unseen {sorted(unseen - set(_MENUS_NOT_DRAWN_HERE))}, "
        f"now drawn {sorted(set(_MENUS_NOT_DRAWN_HERE) - unseen)}"
    )

    refused = _refused_menu_values(offered)
    assert not refused, f"a link would drop these menu values: {refused}"
