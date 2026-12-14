"""A settings file with scanpaths B, C and D draws the same four readings in
the app, through ``render --settings`` and through ``figure_from_settings``.

The app restores the file's selection into Compare's slots; the CLI and the
API read it through `saved_view.read_view`. Both go through one reader of the
selection (`compared_readings.read_compared`), so a reading the app draws is
one the scripts draw too.
"""

from __future__ import annotations

import json

import pytest

from scanpath_studio import api, cli
from scanpath_studio.api import CompareScanpath

pytestmark = pytest.mark.usefixtures("experimental_off")

A = ("l37_273", "l37_273_2_1_1_Ele")
B = ("l7_183", "l7_183_2_1_1_Ele")
C = ("l37_273", "l37_273_2_1_2_Ele")
D = ("l7_183", "l7_183_2_1_2_Ele")
SCREEN = "Paragraph"

C_STYLE = {"fix_color": "#aa3300", "saccade_width": 3.0}
D_STYLE = {"fix_color": "#0033aa", "hollow": True}
C_WINDOW = (14, 22)


@pytest.fixture(scope="module")
def sample():
    return api.load_sample_data(names="canonical")


def _reading(ids, **extra):
    return {
        "participant_id": ids[0],
        "trial_id": ids[1],
        "source": None,
        "screen_id": SCREEN,
        **extra,
    }


def _file(mode: str = "comparison") -> dict:
    """A schema 11 file, as the app's Share → File wrote it for A to D."""
    return {
        "schema": 11,
        "data_source": "Bundled demo",
        "mode": mode,
        "canvas_px": {"width": 2560, "height": 1440},
        "selection": {
            "participant_id": A[0],
            "trial_id": A[1],
            "screen_id": SCREEN,
            "fixation_window": None,
            "window_all_trials": False,
            "compare": _reading(B, fixation_window=None),
            "compare_extras": [
                _reading(C, fixation_window=list(C_WINDOW)),
                _reading(D),
            ],
        },
        "compare": [{}, {}, C_STYLE, D_STYLE],
        "settings": {"show_saccades": True},
    }


def _extras(*, animates: bool = False) -> list[CompareScanpath]:
    return [
        CompareScanpath(
            trial=C, screen=SCREEN, style=C_STYLE, fix_index_range=C_WINDOW
        ),
        CompareScanpath(trial=D, screen=SCREEN, style=D_STYLE),
    ]


def _expected(sample, mode: str):
    common = dict(
        canvas_size=(2560, 1440),
        screen=SCREEN,
        screen_b=SCREEN,
        show_saccades=True,
        extra_scanpaths=_extras(animates=mode == "co_replay"),
    )
    if mode == "co_replay":
        return api.animate_scanpath(
            *sample,
            *A,
            trial_b=B,
            label_a=" · ".join(A),
            label_b=" · ".join(B),
            fix_index_range_b="all",
            **common,
        )
    return api.compare_scanpaths(
        *sample, A, B, fix_index_range_b="all", style_a={}, style_b={}, **common
    )


def test_figure_from_settings_draws_c_and_d(sample):
    actual = api.figure_from_settings(*sample, _file())
    assert actual.to_json() == _expected(sample, "comparison").to_json()


def test_figure_from_settings_co_animates_c_and_d(sample):
    actual = api.figure_from_settings(*sample, _file("co_replay"))
    assert actual.to_json() == _expected(sample, "co_replay").to_json()


def test_render_settings_draws_c_and_d(tmp_path, monkeypatch):
    path = tmp_path / "figure.json"
    path.write_text(json.dumps(_file()))
    drawn = []
    monkeypatch.setattr(
        api, "save_figure", lambda fig, *_args, **_kwargs: drawn.append(fig)
    )
    cli.render(["--settings", str(path), "-o", str(tmp_path / "figure.html")])
    # The CLI loads the demo the file names under its own column names.
    own_names = api.load_sample_data()
    assert [fig.to_json() for fig in drawn] == [
        api.figure_from_settings(*own_names, _file()).to_json()
    ]
    assert len(drawn[0].data) == len(_expected(own_names, "comparison").data)


def test_the_app_restores_the_same_four_readings(monkeypatch):
    from streamlit.testing.v1 import AppTest

    from scanpath_studio import tabs
    from tests.conftest import APP_SCRIPT
    from tests.wire_golden import _Upload

    drawn = []
    real = tabs.make_comparison_figure
    monkeypatch.setattr(
        tabs,
        "make_comparison_figure",
        lambda *a, **k: drawn.append(k.get("extra_trials")) or real(*a, **k),
    )
    tabs._cached_comparison_figure.clear()
    at = AppTest.from_file(APP_SCRIPT, default_timeout=240)
    at.query_params.update(
        {"source": "demo", "participant": A[0], "trial_id": A[1], "screen": SCREEN}
    )
    at.run()
    at.session_state["plot_config_upload"] = _Upload(json.dumps(_file()).encode())
    at.run()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert [tuple(trial) for trial in drawn[-1]] == [C, D]
    selection = at.session_state["_share_selection"]
    assert (
        selection["compare"]["participant_id"],
        selection["compare"]["trial_id"],
    ) == B


def test_the_cli_restyles_and_rewindows_the_saved_c(tmp_path, monkeypatch):
    path = tmp_path / "figure.json"
    path.write_text(json.dumps(_file()))
    drawn = []
    monkeypatch.setattr(
        api, "save_figure", lambda fig, *_args, **_kwargs: drawn.append(fig)
    )
    cli.render(
        [
            "--settings",
            str(path),
            "--fix-index-range-c",
            "15:16",
            "-o",
            str(tmp_path / "figure.html"),
        ]
    )
    (fig,) = drawn
    marked = [t for t in fig.data if t.mode == "markers" and t.name]
    assert len(marked) == 4
    assert len(marked[2].x) == 2


def test_a_c_from_another_dataset_is_left_out_with_a_warning(sample):
    config = _file()
    config["selection"]["compare_extras"][0]["source"] = "Another study"
    with pytest.warns(UserWarning, match="Scanpath C comes from another dataset"):
        fig = api.figure_from_settings(*sample, config)
    marked = [t for t in fig.data if t.mode == "markers" and t.name]
    assert len(marked) == 3


def test_extra_scanpaths_replaces_the_saved_c_and_d(sample):
    fig = api.figure_from_settings(*sample, _file(), extra_scanpaths=[])
    marked = [t for t in fig.data if t.mode == "markers" and t.name]
    assert len(marked) == 2


def test_the_saved_legend_names_name_c_and_d(sample):
    config = _file()
    config["figure_text"] = {"extra_labels": ["Third", None]}
    names = {t.name for t in api.figure_from_settings(*sample, config).data}
    assert "Third" in names


def test_a_label_pattern_names_c_where_the_file_holds_no_name(sample):
    """A file without ``figure_text.extra_labels`` (schema 11) names C by
    its saved label pattern, rendered on C's own reading, as the app does."""
    config = _file()
    config["compare"][2] = {**C_STYLE, "label_pattern": "Third {trial_id}"}
    names = {t.name for t in api.figure_from_settings(*sample, config).data}
    assert f"Third {C[1]}" in names


def test_the_cli_keeps_each_saved_reading_s_letter(tmp_path, monkeypatch):
    """With the saved C left out, ``--fix-index-range-d`` still windows D and
    ``--style-c`` names a scanpath the file does not draw."""
    config = _file()
    config["selection"]["compare_extras"][0]["source"] = "Another study"
    path = tmp_path / "figure.json"
    path.write_text(json.dumps(config))
    drawn = []
    monkeypatch.setattr(
        api, "save_figure", lambda fig, *_args, **_kwargs: drawn.append(fig)
    )
    out = ["-o", str(tmp_path / "figure.html")]
    with pytest.warns(UserWarning, match="Scanpath C comes from another dataset"):
        cli.render(["--settings", str(path), "--fix-index-range-d", "14:15", *out])
    marked = [t for t in drawn[0].data if t.mode == "markers" and t.name]
    assert len(marked) == 3
    assert len(marked[2].x) == 2
    with (
        pytest.warns(UserWarning),
        pytest.raises(SystemExit, match="does not draw"),
    ):
        cli.render(["--settings", str(path), "--style-c", "fix_color=red", *out])
