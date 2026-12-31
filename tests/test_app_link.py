"""A link a script writes (`api.app_link`, `scanpath-studio open`).

It opens the local app on a dataset added from a script, at the reading it
names, with the figure its options describe — the same link 🔗 Share writes
for that view.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

import scanpath_studio.api as sps
from scanpath_studio import cli
from scanpath_studio.dataio import persistence
from scanpath_studio.figures import code_snippet, view_links
from scanpath_studio.figures.code_snippet import _comparable
from scanpath_studio.figures.figure_mode import Mode
from scanpath_studio.figures.link_defaults import expand
from scanpath_studio.figures.view_request import ViewRequest
from scanpath_studio.ui import tabs, url_state
from tests.conftest import APP_SCRIPT
from tests.test_render_every_option import NON_DEFAULT

#: Every option a link carries, off its default.
LINKED = {
    key: value for key, value in NON_DEFAULT.items() if key in view_links.LINKED_OPTIONS
}


@pytest.fixture(autouse=True)
def cache_dir(tmp_path, monkeypatch) -> Path:
    """A private cache folder, with saving on: a link reads the saved work,
    never the user's own."""
    root = tmp_path / "cache"
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    return root


def _query(url: str) -> dict:
    return dict(parse_qsl(urlsplit(url).query, keep_blank_values=True))


def _rail_figure(query: dict, monkeypatch) -> tuple[dict, dict, dict]:
    """The figure keywords the app builds once it has read ``query``: the
    reader seeds the session keys, the rail collects them, and the Scanpath
    view turns them into the builder's keywords."""
    import streamlit as st

    from scanpath_studio.figures import rail_settings
    from scanpath_studio.ui import controls

    words, fixations = sps.load_sample_data(names="canonical")
    first = fixations.iloc[0]
    mask = (fixations["participant_id"] == first["participant_id"]) & (
        fixations["trial_id"] == first["trial_id"]
    )
    state: dict = {}
    monkeypatch.setattr(st, "session_state", state)
    monkeypatch.setattr(st, "query_params", query)
    url_state.apply_url_preset()
    viz = controls._collect_viz_settings(fixations[mask], words)
    figure = rail_settings.snippet_settings_at_api_defaults(
        rail_settings.build_figure_settings(
            viz, effective_show_raw_gaze=viz["show_raw_gaze"]
        )
    )
    return figure, viz, state


def _flags(figure: dict) -> dict:
    return {
        cat: (spec["mode"], spec.get("threshold_ms"))
        for cat, spec in (figure or {}).items()
        if spec.get("mode", "Off") != "Off"
    }


@pytest.mark.parametrize("color_by_line", [False, True])
def test_the_app_draws_the_figure_the_options_describe(color_by_line, monkeypatch):
    """Every option a link carries reaches the figure the app builds as the
    value the script gave it."""
    from scanpath_studio.dataio.selection import included_selection
    from scanpath_studio.figures.plots import normalize_legend_layout

    options = dict(LINKED)
    # Two spellings of the colour field: each on its own.
    if color_by_line:
        options.pop("color_by")
        options.pop("fixation_color_range")  # scales a numeric field only
    else:
        options.pop("color_by_line")
    # The layers the other options style: saccade arrows are drawn on
    # saccades, and a colour range scales the fixations.
    options["show_saccades"] = True
    options["show_fixations"] = True
    figure, viz, state = _rail_figure(_query(sps.app_link("D", **options)), monkeypatch)

    # The settings the Scanpath view draws from the canvas and the rail, not
    # the builder's keywords.
    off_figure = {
        "line_spacing": state.get("global_line_spacing"),
        "scale_text_to_boxes": state.get("global_scale_text_to_boxes"),
        "stimulus_image_opacity": state.get("global_stimulus_image_opacity"),
        "anim_grid_step_ms": viz["anim_grid_step_ms"],
        "anim_max_frames": viz["anim_max_frames"],
        "grow_fixations": viz["anim_grow_fixations"],
        "fade_fixations": viz["anim_fade_fixations"],
        "grow_start": viz["anim_grow_start"],
        "fade_opacity": viz["anim_fade_opacity"],
        "palette": state.get("global_palette"),
        **included_selection(state),
    }
    for key, value in options.items():
        got = (
            off_figure[key]
            if key in off_figure
            else figure.get(key, viz.get(key, "<missing>"))
        )
        if key == "fixation_flags":
            assert _flags(got) == _flags(value), key
        elif key == "legend_layout":
            assert normalize_legend_layout(got) == normalize_legend_layout(value)
        elif key == "saccade_type_colors":
            # The rail colours every class but *other*.
            assert {cls: value[cls] for cls in got} == got, key
        else:
            assert _comparable(got) == _comparable(value), key


def test_a_link_and_share_write_the_same_view_alike(monkeypatch):
    """What 🔗 Share writes for a view that the script's options describe is
    the script's link, setting for setting."""
    import streamlit as st

    options = {
        "show_heatmap": True,
        "heatmap_sigma_px": 12.0,
        "saccade_style": "dot",
        "fixation_flags": {"long": {"mode": "Hide", "threshold_ms": 700}},
        "legend_layout": {"saccades": {"position": "right-outside"}},
    }
    linked = _query(sps.app_link("D", "p1", "t1", **options))
    state = {
        **view_links.options_state(options),
        "_share_selection": {"participant_id": "p1", "trial_id": "t1"},
    }
    monkeypatch.setattr(st, "session_state", state)
    shared = dict(parse_qsl(url_state._build_share_query("not an upload")[0]))
    shared.pop("setup_provenance", None)
    linked.pop("dataset")
    assert shared == linked


def test_an_option_a_link_cannot_carry_is_named():
    with pytest.raises(TypeError, match="stimulus_image .*image file"):
        sps.app_link("D", stimulus_image="page.png")
    with pytest.raises(TypeError, match="no figure option is called show_wrods"):
        sps.app_link("D", show_wrods=True)
    with pytest.raises(ValueError, match="fixation_opacity=7"):
        sps.app_link("D", fixation_opacity=7)
    with pytest.raises(ValueError, match="screen belongs to a trial"):
        sps.app_link("D", screen="intro")
    with pytest.raises(ValueError, match="port"):
        sps.app_link("D", port=0)
    with pytest.raises(ValueError, match="other"):
        sps.app_link("D", saccade_type_colors={"other": "#123456"})
    with pytest.raises(TypeError, match="title .*pattern"):
        sps.app_link("D", title="Pilot")
    # Values the app would read otherwise than `plot_scanpath` draws them.
    with pytest.raises(ValueError, match="whole number"):
        sps.app_link(
            "D", fixation_flags={"short": {"mode": "Hide", "threshold_ms": 80.5}}
        )
    with pytest.raises(ValueError, match="at most 2,000"):
        sps.app_link("D", illustration_text="x" * 3000)


def test_a_replay_without_fixations_reopens_without_them(monkeypatch):
    """As Share writes it: a replay link with the fixations off says so."""
    query = _query(sps.app_link("D", animate=True, show_fixations=False))
    assert query["replay_fixations"] == "0"
    _, _, state = _rail_figure(query, monkeypatch)
    assert state["single_animate"] is True
    assert state["global_show_fixations"] is False


def test_ids_are_spelled_as_the_app_spells_them():
    query = _query(sps.app_link("D", 7.0, 101.0))
    assert (query["participant"], query["trial_id"]) == ("7", "101")
    with pytest.raises(TypeError, match="show_legend .*comparison"):
        sps.app_link("D", show_legend=False)


def test_none_keeps_the_app_s_own_value():
    """``None`` names no setting, as a keyword left out names none — except
    where it is the API's own choice."""
    assert _query(
        sps.app_link(
            "D",
            show_text=None,
            background_color=None,
            saccade_style=None,
            highlight_column=None,
        )
    ) == {"dataset": "D", "v": "2"}
    assert _query(sps.app_link("D", heatmap_metric=None))["heatmap_metric"] == "counts"


def test_illustration_is_plot_scanpath_s_design():
    assert _query(
        sps.app_link("D", illustration=True, show_fixation_index=True)
    ) == _query(
        sps.app_link("D", **{**sps.ILLUSTRATION_PRESET, "show_fixation_index": True})
    )


def test_the_link_names_the_dataset_reading_and_port():
    url = sps.app_link(
        "Pilot 3", "p 7", "t&12", screen="intro", port=8600, animate=True
    )
    assert url.startswith("http://localhost:8600/?")
    assert _query(url) == {
        "v": "2",
        "dataset": "Pilot 3",
        "participant": "p 7",
        "trial_id": "t&12",
        "screen": "intro",
        "tab": "animation",
    }
    assert _query(sps.app_link("Pilot 3")) == {"dataset": "Pilot 3", "v": "2"}


def test_the_link_opens_comparisons_on_a_match_field(capsys):
    """`match=` goes on the link as given; `open --match` writes the same."""
    url = sps.app_link("Pilot 3", "p7", match="source_trial", show_heatmap=True)
    assert _query(url)["match"] == "source_trial"
    assert _query(sps.app_link("Pilot 3", match="same_text"))["match"] == "same_text"
    assert "match" not in _query(sps.app_link("Pilot 3"))
    cli.main(
        ["open", "Pilot 3", "-p", "p7", "--match", "source_trial", "--heatmap"]
        + ["--print"]
    )
    assert capsys.readouterr().out.strip() == url


@pytest.mark.parametrize(("match", "error"), [("", ValueError), (3, TypeError)])
def test_a_match_that_names_no_field_is_refused(match, error):
    with pytest.raises(error, match="match"):
        sps.app_link("Pilot 3", match=match)


def test_the_link_opens_comparisons_in_its_overlay(capsys):
    """`match_view=` rides beside `match=`; `open --match-view` writes the same."""
    url = sps.app_link("Pilot 3", match="source_trial", match_view="Overlay")
    assert _query(url)["match_view"] == "overlay"
    cli.main(
        ["open", "Pilot 3", "--match", "source_trial", "--match-view", "overlay"]
        + ["--print"]
    )
    assert capsys.readouterr().out.strip() == url


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"match_view": "overlay"}, "pass match="),
        ({"match": "x", "match_view": "pile"}, "one of"),
    ],
)
def test_a_match_view_needs_a_match_and_a_view(kwargs, message):
    with pytest.raises(ValueError, match=message):
        sps.app_link("Pilot 3", **kwargs)


# ---------------------------------------------------------------------------
# scanpath-studio open
# ---------------------------------------------------------------------------
def _render_flags(options: dict) -> list[str]:
    """The `render` flags the Share → Code snippet writes for ``options``."""
    defaults = sps.figure_options("static")
    state = code_snippet.ViewRequest(
        mode=Mode.STATIC,
        settings={**defaults, **options},
        participant="p",
        trial="t",
    )
    source = code_snippet.SnippetSource(kind=code_snippet.SOURCE_DEMO, label="demo")
    command, unsupported = code_snippet.cli_snippet(source, state)
    assert unsupported == []
    argv = shlex.split(command.replace(" \\\n", " "))
    # Drop the input, the reading and the output: `open` names its own.
    out, words = [], iter(argv[2:])
    for word in words:
        if word in ("--sample", "--show-raw-gaze", "--sample-raw-gaze"):
            continue
        if word in ("-p", "-t", "-o", "--output"):
            next(words)
            continue
        out.append(word)
    return out


def test_open_takes_render_s_figure_flags_as_they_are(capsys):
    """The `render` flags the code snippet writes for a figure give `open` the
    link `app_link` writes for that figure's options."""
    options = {
        **{k: v for k, v in LINKED.items() if k != "palette"},
        "show_fixations": True,
        "show_saccades": True,
    }
    # The options the snippet writes a flag for: the rest style a layer that
    # is off, or belong to the replay.
    written = code_snippet.figure_kwargs(
        {**sps.figure_options("static"), **options}, Mode.STATIC
    )
    assert set(options) - set(written) <= {
        "anim_grid_step_ms",
        "anim_max_frames",
        "gaze_history",
        "gaze_trail_ms",
        "gaze_hold",
        "gaze_fade",
        "highlight_current_word",
        "grow_fixations",
        "fade_fixations",
        "grow_start",
        "fade_opacity",
        "trail_fixations",
        "trail_length",
        "gaze_spotlight",
        "spotlight_size",
        "spotlight_shade",
        "estimate_onsets",
        "fixation_gap_ms",
        "heatmap_color_range",
        "highlight_tags",
        "highlight_text_color",
        "plot_frame_color",
        "show_fixations",
        "show_raw_gaze",
        "show_saccades",
    }
    replay = [
        "--anim-grid-step-ms",
        "50",
        "--anim-max-frames",
        "200",
        "--gaze-history",
        "trail",
        "--gaze-trail-ms",
        "300",
        "--gaze-hold",
        "--gaze-fade",
        "--highlight-current-word",
        "--grow-fixations",
        "--fade-fixations",
        "--grow-start",
        "0.4",
        "--fade-opacity",
        "0.5",
        "--trail-fixations",
        "--trail-length",
        "1",
        "--gaze-spotlight",
        "--spotlight-size",
        "0.3",
        "--spotlight-shade",
        "0.5",
        "--estimate-onsets",
        "--fixation-gap-ms",
        "30",
    ]
    cli.main(
        ["open", "D", "-p", "p", "-t", "t", "--print", *_render_flags(options), *replay]
    )
    printed = capsys.readouterr().out.strip()
    assert _query(printed) == _query(
        sps.app_link(
            "D",
            "p",
            "t",
            **written,
            anim_grid_step_ms=50.0,
            anim_max_frames=200,
            gaze_history="trail",
            gaze_trail_ms=300,
            gaze_hold=True,
            gaze_fade=True,
            highlight_current_word=True,
            grow_fixations=True,
            fade_fixations=True,
            grow_start=0.4,
            fade_opacity=0.5,
            trail_fixations=True,
            trail_length=1,
            gaze_spotlight=True,
            spotlight_size=0.3,
            spotlight_shade=0.5,
            estimate_onsets=True,
            fixation_gap_ms=30,
        )
    )


def test_open_carries_the_window_and_the_player(capsys):
    cli.main(
        [
            "open",
            "D",
            "--print",
            "--animate",
            "--fixation-index-range",
            "2:9",
            "--illustration-label",
            "show",
            "--playback-speed",
            "2",
            "--no-autoplay",
        ]
    )
    assert _query(capsys.readouterr().out.strip()) == _query(
        sps.app_link(
            "D",
            animate=True,
            fixation_index_range=(2, 9),
            illustration_label="show",
            playback_speed=2.0,
            autoplay=False,
        )
    )


def test_open_refuses_a_none_it_cannot_carry(capsys):
    with pytest.raises(SystemExit):
        cli.main(["open", "D", "--highlight-column", "", "--print"])
    assert "--highlight-column '': a link can't say none" in capsys.readouterr().err


def test_open_refuses_render_s_own_flags(capsys):
    with pytest.raises(SystemExit):
        cli.main(["open", "D", "--sample", "--stimulus-image", "x.png", "--print"])
    err = capsys.readouterr().err
    assert "--sample, --stimulus-image: render's, not open's" in err
    # `--stimulus-image` is not read as `--stimulus-image-opacity`.
    with pytest.raises(SystemExit):
        cli.main(["open", "D", "--stimulus-image", "0.5", "--print"])


def test_open_opens_the_link_in_a_running_app(monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(cli, "_app_running", lambda port, timeout=1.0: True)
    monkeypatch.setattr("webbrowser.open", opened.append)
    monkeypatch.setattr(cli, "launch_app", lambda args: pytest.fail("started"))
    cli.main(["open", "D", "-t", "t1", "--port", "8600", "--heatmap"])
    assert opened == [capsys.readouterr().out.strip()]
    assert opened[0].startswith("http://localhost:8600/?dataset=D&trial_id=t1")


def test_open_starts_the_app_when_none_is_running(monkeypatch):
    started, waiting = [], []
    monkeypatch.setattr(cli, "_app_running", lambda port, timeout=1.0: False)
    monkeypatch.setattr(cli, "launch_app", started.append)
    monkeypatch.setattr(
        cli, "_open_when_ready", lambda url, port: waiting.append((url, port))
    )

    class _Inline:
        """The waiting thread, run where it is started."""

        def __init__(self, target, args, daemon):
            self._run = lambda: target(*args)

        def start(self):
            self._run()

    monkeypatch.setattr("threading.Thread", _Inline)
    cli.main(["open", "D", "--port", "8600"])
    assert started == [["--server.port=8600", "--server.headless=true"]]
    assert waiting == [("http://localhost:8600/?dataset=D&v=2", 8600)]


# ---------------------------------------------------------------------------
# End to end: a dataset a script added, opened by the link a script wrote
# ---------------------------------------------------------------------------


@pytest.mark.timeout(400)
def test_an_added_dataset_opens_on_the_linked_reading(cache_dir):
    from streamlit.testing.v1 import AppTest

    words, fixations = sps.load_sample_data(names="canonical")
    sps.add_dataset("Linked pilot", words, fixations, select=False)
    trials = sps.list_trials(words, fixations)
    second = trials.iloc[1]
    url = sps.app_link(
        "Linked pilot",
        second["participant_id"],
        second["trial_id"],
        show_heatmap=True,
        saccade_style="dot",
    )

    # Named as Share names it, so the app checks the tables rather than
    # asking whether they are the sender's.
    query = _query(url)
    assert query["dataset_id"] and query["dataset_digest"]

    at = AppTest.from_file(APP_SCRIPT)
    for key, value in query.items():
        at.query_params[key] = value
    at.run(timeout=240)
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]
    assert not [i.value for i in at.info if "link" in i.value]
    assert not [w.value for w in at.warning if "link" in w.value]
    assert at.session_state["data_source_choice"] == "Linked pilot"
    selection = at.session_state["_share_selection"]
    assert (selection["participant_id"], selection["trial_id"]) == (
        str(second["participant_id"]),
        str(second["trial_id"]),
    )
    assert at.session_state["global_show_heatmap"] is True
    assert at.session_state["global_saccade_style"] == "Dotted"


def test_a_dataset_not_saved_here_is_named_alone(cache_dir):
    """Nothing saved under the name: the link names it, and the app says it is
    missing when it opens the link."""
    assert _query(sps.app_link("Elsewhere")) == {"dataset": "Elsewhere", "v": "2"}


def test_a_saved_dataset_is_named_as_its_list_shows_it(cache_dir):
    words, fixations = sps.load_sample_data(names="canonical")
    sps.add_dataset("Pilot 3", words, fixations)
    query = _query(sps.app_link("pilot 3"))
    assert query["dataset"] == "Pilot 3"
    assert set(query) == {"dataset", "dataset_id", "dataset_digest", "v"}


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Sample data", {"source": "demo"}),
        ("sample DATA", {"source": "demo"}),
        ("Bundled demo", {"source": "demo"}),
        ("bundled DEMO", {"source": "demo"}),
        ("PoTeC", {"source": "corpus", "corpus": "potec"}),
        (
            "PoTeC — Potsdam Textbook Corpus",
            {"source": "corpus", "corpus": "potec"},
        ),
        ("OneStop · Ordinary reading", {"source": "onestop_ordinary"}),
        ("onestop · repeated reading", {"source": "onestop_repeated"}),
    ],
)
def test_a_dataset_the_app_ships_is_named_as_share_names_it(name, expected):
    """The app reads ``?dataset=`` as one someone added, so the demo and the
    public corpora travel as ``?source=``, as 🔗 Share writes them. A name is
    the one the list shows: a public corpus's short name."""
    assert _query(sps.app_link(name)) == {**expected, "v": "2"}


def test_a_renamed_dataset_the_app_ships_is_found_by_its_new_name():
    renamed = {"Bundled demo": "Wolf pilot"}
    assert view_links.builtin_source_params("wolf PILOT", renamed) == {"source": "demo"}
    assert view_links.builtin_source_params("Wolf pilot") is None


def test_the_saved_names_reach_the_link(cache_dir):
    """A built-in renamed in the app is saved as an alias in the session, and
    the link finds it by that name."""
    import json

    from scanpath_studio.shared.constants import DATASET_ALIASES_KEY

    words, fixations = sps.load_sample_data(names="canonical")
    sps.add_dataset("Pilot 3", words, fixations, select=False)
    manifest_path = cache_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["session"][DATASET_ALIASES_KEY] = {"Bundled demo": "Wolf pilot"}
    manifest_path.write_text(json.dumps(manifest))

    assert persistence.stored_dataset_aliases() == {"Bundled demo": "Wolf pilot"}
    assert _query(sps.app_link("Wolf pilot")) == {"source": "demo", "v": "2"}


@pytest.mark.parametrize("kind", ["static", "comparison"])
def test_every_figure_option_is_linked_or_named_unlinkable(kind):
    """A new figure option a link drops would make `app_link` and `open`
    refuse it as unknown, though `figure_options` lists it."""
    missing = (
        set(sps.figure_options(kind))
        - view_links.LINKED_OPTIONS
        - set(view_links.UNLINKABLE_OPTIONS)
    )
    assert not missing, sorted(missing)


def test_link_can_hide_every_saccade_type(monkeypatch):
    figure, _, _ = _rail_figure(
        _query(sps.app_link("D", saccade_types=[])), monkeypatch
    )
    assert list(figure["saccade_types"]) == []


@pytest.mark.parametrize(
    ("status", "body", "ready"),
    [
        (200, b"ok", True),
        (200, b"<html>", False),
        (200, b"okay", False),
        (503, b"ok", False),
        (None, None, False),
    ],
)
def test_ready_requires_streamlit_health_body(monkeypatch, status, body, ready):
    import io

    from scanpath_studio import cli

    def reply(url, timeout):
        if status is None:
            raise TimeoutError
        stream = io.BytesIO(body)
        stream.status = status
        return stream

    monkeypatch.setattr("urllib.request.urlopen", reply)
    assert cli._app_running(8123) is ready


def test_script_corpus_names_cover_the_live_registry():
    from scanpath_studio.dataio import corpora
    from scanpath_studio.ui import dataset_registry

    assert corpora.PUBLIC_DATASET_NAMES == {
        label: spec["short"]
        for label, spec in dataset_registry.public_dataset_registry().items()
    }


def test_a_link_can_name_one_eye():
    from scanpath_studio import api

    url = api.app_link("Sample data", eye="right")
    assert "eye=R" in url
    assert "eye=" not in api.app_link("Sample data", eye="Both", show_heatmap=True)


def test_the_link_lays_out_the_match_grid(capsys):
    """`match_columns=` rides beside `match=`; `open --match-columns` writes
    the same."""
    url = sps.app_link("Pilot 3", match="same_text", match_columns=3)
    assert _query(url)["match_columns"] == "3"
    cli.main(
        ["open", "Pilot 3", "--match", "same_text", "--match-columns", "3", "--print"]
    )
    assert capsys.readouterr().out.strip() == url


@pytest.mark.parametrize("shown", [True, False])
def test_the_link_puts_the_selected_trial_in_the_match_grid(shown, capsys):
    """`match_selected=` rides beside `match=`; `open --match-selected` writes
    the same, and neither says anything unless it is given."""
    url = sps.app_link("Pilot 3", match="same_text", match_selected=shown)
    assert _query(url)["match_selected"] == ("1" if shown else "0")
    flag = "--match-selected" if shown else "--no-match-selected"
    cli.main(["open", "Pilot 3", "--match", "same_text", flag, "--print"])
    assert capsys.readouterr().out.strip() == url
    assert "match_selected" not in _query(sps.app_link("Pilot 3", match="same_text"))


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"match_selected": True}, ValueError),
        ({"match": "same_text", "match_selected": 1}, TypeError),
        ({"match_columns": 3}, ValueError),
        ({"match": "same_text", "match_columns": 7}, ValueError),
        ({"trial_summary_fields": "participant_id"}, TypeError),
        ({"match": "same_text", "match_columns": 2.0}, TypeError),
    ],
)
def test_a_layout_the_app_lacks_is_refused(kwargs, error):
    with pytest.raises(error):
        sps.app_link("Pilot 3", **kwargs)


@pytest.mark.parametrize(
    ("fields", "flag", "param", "value"),
    [
        (
            ["participant_id", "@fixation_count"],
            "participant_id,@fixation_count",
            "trial_summary_fields",
            "participant_id,@fixation_count",
        ),
        ([], "[]", "trial_summary_fields_json", "[]"),
        (["a,b"], '["a,b"]', "trial_summary_fields_json", '["a,b"]'),
    ],
)
def test_the_link_names_the_trial_summary(fields, flag, param, value, capsys):
    """The summary's fields go on the link in order; a name with a comma, or
    none at all, as JSON. `open` writes the same from the flag of that name."""
    url = sps.app_link("Pilot 3", trial_summary_fields=fields)
    assert _query(url)[param] == value
    cli.main(["open", "Pilot 3", f"--{param.replace('_', '-')}", flag, "--print"])
    assert capsys.readouterr().out.strip() == url


# ---------------------------------------------------------------------------
# Share → Code → Open it in the app
# ---------------------------------------------------------------------------
def _python_url(python: str) -> str:
    """The link the Python code opens."""
    import webbrowser
    from unittest.mock import patch

    with patch.object(webbrowser, "open") as opened:
        exec(compile(python, "<share>", "exec"), {})  # noqa: S102
    (url,) = opened.call_args.args
    return url


def _cli_url(command: str, capsys) -> str:
    """The link the command opens."""
    argv = shlex.split(command.replace("\\\n", " "))
    assert argv[:2] == ["scanpath-studio", "open"]
    end = argv.index("--") if "--" in argv else len(argv)
    capsys.readouterr()
    cli.main([*argv[1:end], "--print", *argv[end:]])
    return capsys.readouterr().out.strip()


@pytest.mark.parametrize("name", sorted(LINKED))
def test_the_rail_s_keywords_come_back_from_its_session_keys(name):
    """`state_options` is the way back from `options_state`: the keywords it
    names set the keys they were read from."""
    if name == "fixation_index_range":
        pytest.skip("the caller's: it belongs to one reading")
    state = view_links.options_state({name: LINKED[name]})
    again = view_links.options_state(view_links.state_options(state))
    assert {key: _comparable(again[key]) for key in state} == {
        key: _comparable(value) for key, value in state.items()
    }


@pytest.mark.parametrize("by_type", [False, True])
def test_the_code_opens_the_same_link_in_python_and_on_the_cli(by_type, capsys):
    options = {k: v for k, v in LINKED.items() if k != "color_by_line"}
    options["saccade_color_mode"] = "By type" if by_type else "One color"
    if not by_type:
        # The flag switches the colours by type on, so the command omits it.
        options.pop("saccade_type_colors")
    view = ViewRequest(
        mode=Mode.REPLAY,
        settings=options,
        participant="-p 1",
        trial="it's",
        screen="intro",
        eye="L",
    )
    match = {"match": "same_text", "match_view": "grid", "match_columns": 3}
    match["match_selected"] = not by_type
    code = code_snippet.app_code("Pilot 3", view, match)
    link = sps.app_link(
        "Pilot 3", "-p 1", "it's", screen="intro", animate=True, eye="L",
        **match, **options,
    )  # fmt: skip
    assert _query(_python_url(code.python)) == _query(link)
    assert _query(_cli_url(code.cli, capsys)) == _query(link)


def _plain(query: dict) -> dict:
    """The settings of a link, with a whole number spelled one way."""
    return {
        key: re.sub(r"(\d)\.0\b", r"\1", value)
        for key, value in query.items()
        if key != "dataset"
    }


def _written(state: dict, monkeypatch, *, explicit: bool = False):
    """The code for a session holding ``state``, and the link Share writes."""
    import streamlit as st

    monkeypatch.setattr(st, "session_state", state)
    options = url_state._app_code_options(explicit=explicit)
    code = code_snippet.app_code("D", ViewRequest(settings=options))
    return code, dict(parse_qsl(url_state._build_share_query("not an upload")[0]))


@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize(
    "name", [None, *sorted(set(LINKED) - {"fixation_index_range"})]
)
def test_one_changed_setting_opens_alike_from_every_form(
    name, explicit, monkeypatch, capsys
):
    """A session with one setting off its default: the Python code sets what
    Share writes for it, and the command sets what the Python code does, but for
    what the panel says it can't."""
    from scanpath_studio.ui import controls

    changed = view_links.options_state({name: LINKED[name]}) if name else {}
    state = {**controls.fresh_settings(), **changed}
    code, shared = _written(state, monkeypatch, explicit=explicit)
    python = _plain(_query(_python_url(code.python)))
    command = _plain(_query(_cli_url(code.cli, capsys)))
    shared = _plain(shared)
    assert python.items() <= shared.items()
    unsaid = _plain(
        view_links.settings_params(
            view_links.options_state(
                {
                    option: value
                    for option, value in view_links.state_options(state).items()
                    if option in code.cli_unsupported
                }
            )
        )
    )
    # The grid's flag also ticks its Auto box, which Python leaves alone.
    extra = {"coordinate_grid_auto": "1"}
    assert command.items() <= (extra | python).items()
    assert python.items() - command.items() <= unsaid.items()
    if not explicit:
        assert set(code.cli_unsupported) <= {"saccade_type_colors"}


def test_a_value_left_under_a_switched_off_layer_does_not_switch_it_on(
    monkeypatch, capsys
):
    from scanpath_studio.ui import controls

    state = {
        **controls.fresh_settings(),
        **view_links.options_state({"coordinate_grid_spacing": 50, "crop_margin": 20}),
        "global_show_coordinate_grid": False,
        "global_fit_to_monitor": True,
    }
    code, _ = _written(state, monkeypatch)
    command = _plain(_query(_cli_url(code.cli, capsys)))
    assert command == _plain(_query(_python_url(code.python)))
    assert (command["show_coordinate_grid"], command["fit_to_monitor"]) == ("0", "1")


def test_a_stimulus_switched_off_takes_its_layers_with_it(monkeypatch):
    from scanpath_studio.ui import controls

    state = {
        **controls.fresh_settings(),
        "global_show_stimulus": False,
        "global_highlight_style": "Mark border",
    }
    code, _ = _written(state, monkeypatch)
    assert "show_text=False" in code.python
    assert "highlight_style" not in code.python


def test_every_setting_of_a_link_is_written_named_or_page_chrome():
    """A new link setting reaches the code that opens the app, or the note on
    what the code leaves out."""
    from scanpath_studio.figures.settings_kinds import LINK_FIELDS

    written = {
        *view_links._SAME_VALUE.values(),
        *(key for pair in view_links._AUTO_VALUE.values() for key in pair),
        *view_links.options_state(
            {k: v for k, v in LINKED.items() if k != "color_by_line"}
        ),
        "global_bg_custom",
        "global_illustration_label",
        "global_show_stimulus",
        "global_x_axis_title",
        "global_y_axis_title",
        "single_fix_range",
        "single_eye",
        "trial_chip_fields",
        "multi_n_cols",
        "multi_show_selected",
    }
    noted = {key for keys in url_state.APP_CODE_LEFT_OUT.values() for key in keys}
    chrome = {"single_show_chips", "single_data_panel"}
    # A comparison's, which the note names whole.
    comparison = {"global_show_legend"}
    left = {
        field.state_key
        for field in LINK_FIELDS
        if not field.state_key.startswith(("cmp", "single_compare"))
    } - written - noted - chrome - comparison  # fmt: skip
    # A category's own marker travels with it only while it is on.
    assert {key for key in left if not key.startswith("global_fixclass_")} == set()


def test_open_does_not_call_a_built_in_dataset_missing(capsys):
    cli._warn_unsaved_dataset("sample data")
    assert capsys.readouterr().err == ""
    cli._warn_unsaved_dataset("Pilot 9")
    assert "No dataset named" in capsys.readouterr().err


def test_the_note_names_a_changed_screen_and_the_code_the_chosen_summary():
    view = ViewRequest(participant="p1", trial="t1")
    at, notes = _app_code_panel(
        "Bundled demo",
        view,
        global_canvas_width=1000,
        trial_chip_fields=["-odd", "@fixation_count"],
        _trial_summary_seeded=["participant_id"],
        snippet_flavor=url_state._SNIPPET_FLAVORS[1],
    )
    assert "leaves out the screen setup" in notes
    assert "--trial-summary-fields=-odd,@fixation_count" in at.code[0].value


def test_the_command_opens_a_dataset_named_like_a_flag(capsys):
    code = code_snippet.app_code("--pilot", ViewRequest(participant="p1"))
    assert _query(_cli_url(code.cli, capsys)) == _query(sps.app_link("--pilot", "p1"))


def test_every_built_in_dataset_has_a_name_the_code_can_open(monkeypatch):
    """The name the code gives a source is one `app_link` reads as that source."""
    import streamlit as st

    from scanpath_studio.shared.constants import AUTHOR_CHOICE
    from scanpath_studio.ui.dataset_registry import public_dataset_registry

    monkeypatch.setattr(st, "session_state", {})
    for choice in {*view_links.SHAREABLE_SOURCES, *public_dataset_registry()}:
        name = url_state._app_code_name(choice)
        if choice == AUTHOR_CHOICE:
            assert name is None
            continue
        query = _query(sps.app_link(name))
        query.pop("v")
        shared = dict(parse_qsl(url_state._build_share_query(choice)[0]))
        assert query == {k: v for k, v in shared.items() if k in ("source", "corpus")}


@pytest.fixture
def share_app(monkeypatch):
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "0")
    at = AppTest.from_file(str(APP_SCRIPT), default_timeout=120)
    at.query_params["source"] = "demo"
    at.session_state["share_section"] = url_state.SHARE_CODE
    at.session_state["snippet_purpose"] = url_state.SNIPPET_APP
    return at


def test_the_code_asks_for_the_replay_the_still_figure_stands_in_for(
    share_app, monkeypatch
):
    monkeypatch.setattr(tabs, "_estimate_prompt", lambda _readings: "Ask first.")
    share_app.session_state["single_animate"] = True
    at = share_app.run()
    assert not at.exception, at.exception
    assert any(w.value == "Ask first." for w in at.warning)
    code = at.session_state["_app_code_current"]
    assert "animate=True" in code.python and "--animate" in code.cli


@pytest.mark.timeout(300)
def test_the_share_subtab_writes_the_code_for_the_open_view(share_app, capsys):
    """An untouched session names the reading alone; a changed setting joins it,
    and every option together is the Share link's figure."""
    at = share_app.run()
    assert not at.exception, at.exception
    reading = at.session_state["_share_selection"]
    ids = (reading["participant_id"], reading["trial_id"])
    options = {"screen": reading.get("screen_id")}
    code = at.session_state["_app_code_current"]
    assert _query(_python_url(code.python)) == _query(
        sps.app_link("Sample data", *ids, **options)
    )

    at.session_state["global_show_heatmap"] = True
    at.session_state["global_saccade_color"] = "#123456"
    at.run()
    code = at.session_state["_app_code_current"]
    link = sps.app_link(
        "Sample data", *ids, **options, show_heatmap=True, saccade_color="#123456"
    )
    assert _query(_python_url(code.python)) == _query(link)
    assert _query(_cli_url(code.cli, capsys)) == _query(link)

    at.session_state["snippet_explicit"] = True
    at.run()
    assert not at.exception, at.exception
    code = at.session_state["_app_code_current"]
    opened = _query(_python_url(code.python))
    at.session_state["share_section"] = url_state.SHARE_LINK
    at.run()
    shared = expand(dict(parse_qsl(at.session_state["_share_query_current"][0])))
    # Left out of the link while they are the ones the app chose itself.
    assert opened.pop("trial_summary_fields")
    assert opened.items() <= shared.items()
    assert opened["show_heatmap"] == "1"


def _share_panel():
    import streamlit as st

    from scanpath_studio.ui.url_state import _render_code_snippet_body

    _render_code_snippet_body(st.session_state["choice"])


def _app_code_panel(choice: str, view: ViewRequest, **session):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_share_panel)
    at.session_state["choice"] = choice
    at.session_state[code_snippet.SNIPPET_STATE_KEY] = view
    at.session_state["snippet_purpose"] = url_state.SNIPPET_APP
    for key, value in session.items():
        at.session_state[key] = value
    at.run(timeout=60)
    assert not at.exception, at.exception
    return at, " ".join(element.value for element in at.caption)


def test_the_code_says_what_it_needs_and_leaves_out():
    view = ViewRequest(mode=Mode.COMPARISON, participant="p1", trial="t1", title="T")
    at, notes = _app_code_panel(
        "Pilot 3",
        view,
        _datasets={"Pilot 3": {}},
        global_stimulus_image_scale=1.5,
    )
    assert "**Pilot 3** by name" in notes
    assert (
        "leaves out the compared scanpaths, the title and "
        "the stimulus image's alignment" in notes
    )
    # Scanpath A alone is what an app_link can name.
    assert "participant='p1'" in at.code[0].value
    _, notes = _app_code_panel(
        "Bundled demo", ViewRequest(participant="p1", trial="t1")
    )
    assert "leaves out" not in notes and "by name" not in notes


def test_the_window_is_named_only_once_it_was_cut():
    chosen = {
        "single_fix_range": (3, 9),
        "_share_selection": {"full_fix_range": (1, 20)},
    }
    view = ViewRequest(participant="p1", trial="t1")
    at, _ = _app_code_panel("Bundled demo", view, **chosen)
    assert "fixation_index_range" not in at.code[0].value
    at, _ = _app_code_panel(
        "Bundled demo", view, **chosen, single_fix_range_user_set=True
    )
    assert "fixation_index_range=(3, 9)" in at.code[0].value


def test_a_comparisons_view_is_named_by_its_match():
    view = ViewRequest(participant="p1", trial="t1")
    at, _ = _app_code_panel(
        "Bundled demo",
        view,
        _match_share="same_text",
        multi_n_cols=3,
        multi_show_selected=True,
    )
    assert "match='same_text'" in at.code[0].value
    assert "match_columns=3" in at.code[0].value
    assert "match_selected=True" in at.code[0].value


@pytest.mark.parametrize("explicit", [False, True])
def test_show_every_option_says_the_selected_trial_is_left_out(explicit, monkeypatch):
    """The compact code names *Show selected trial* only while it is on."""
    state = {"_match_share": "same_text", "multi_show_selected": False}
    monkeypatch.setattr(url_state.st, "session_state", state)
    page = url_state._app_code_page(explicit=explicit)
    assert page.get("match_selected") is (False if explicit else None)


def test_an_unsaved_drawing_has_no_name_to_open():
    from scanpath_studio.shared.constants import AUTHOR_CHOICE

    at, notes = _app_code_panel(AUTHOR_CHOICE, ViewRequest(participant="p", trial="t"))
    assert "Save this drawing" in notes
    assert not at.code
