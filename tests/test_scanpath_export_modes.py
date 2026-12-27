"""The Scanpath View's subtabs and data panel in each mode, the way the app
draws them.

Each case boots the app on the bundled demo, opens a subtab (Export, Stimulus)
or the data panel in one mode of the view, and runs it again; the Export cases
also drive the bundle and the replay's clip through a build. None may raise.
With ``SCANPATH_SNAPSHOT`` set, each case writes its rendered tree
(`tests/element_tree.py`), so a change that only moves code in the view can be
checked against main's.
"""

from __future__ import annotations

import re

import pytest

from scanpath_studio.shared.constants import SUBTAB_STIMULUS
from scanpath_studio.shared.constants import SYNTHETIC_CHOICE as SYNTHETIC_SOURCE
from scanpath_studio.ui.trial_picker import TRIAL_SORT_DEFAULT
from tests.conftest import (
    APP_SCRIPT,
    SUBTAB_EXPORT,
    SUBTAB_KEY,
    editor_key,
)
from tests.element_tree import snapshot, write_snapshot

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest

COMPARE = {"single_compare_toggle": True}
REPLAY = {"single_animate": True}
EXPORT = {SUBTAB_KEY: SUBTAB_EXPORT}

#: Session values each case sets after the first run, in Full mode.
CASES: dict[str, dict] = {
    "export_static": EXPORT,
    "export_redacted": {**EXPORT, "global_redact_text": True},
    "export_essentials": {**EXPORT, "ui_mode": "essentials"},
    "export_comparison": {**EXPORT, **COMPARE},
    "export_replay": {**EXPORT, **REPLAY},
    "export_replay_gif": {**EXPORT, **REPLAY, "anim_export_format": "GIF"},
    "export_co_replay": {**EXPORT, **REPLAY, **COMPARE},
    "stimulus": {SUBTAB_KEY: SUBTAB_STIMULUS},
    "data_panel": {"single_data_panel": "Fixations"},
    "data_panel_aois_replay": {"single_data_panel": "AOIs", **REPLAY},
}

#: A bundle's file name carries the time it was built.
_BUILT_AT = re.compile(r"scanpath_export_\d{8}_\d{6}")
#: A build's timings.
_SECONDS = re.compile(r"\d+(?:\.\d+)?\s?s\b")


def _stable(text: str) -> str:
    return _SECONDS.sub("#s", _BUILT_AT.sub("scanpath_export_#", text))


def _view(name: str) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    at.session_state["ui_mode"] = "full"
    for key, value in CASES[name].items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    return at


@pytest.mark.parametrize("name", list(CASES))
def test_the_subtabs_draw_in_every_mode(name):
    write_snapshot(f"export-{name}", _stable(snapshot(_view(name))))


def _export_view() -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.session_state[SUBTAB_KEY] = SUBTAB_EXPORT
    at.run()
    assert not at.exception, at.exception
    at.session_state["ui_mode"] = "full"
    at.run()
    assert not at.exception, at.exception
    return at


def test_bundle_plan_counts_only_trials_with_the_selected_screen():
    at = _export_view()
    at.multiselect(key=editor_key(at, "bulk_export_screens")).set_value(["Title"])
    at.run()
    assert not at.exception, at.exception
    captions = [note.value for note in at.caption]
    assert "Exports 6 of 36 trials: 6 figure files." in captions
    assert not any("will be exported" in note for note in captions)
    assert len([p for p in at.get("popover") if p.proto.popover.label == "Cite"]) == 1


def test_the_bundle_builds_and_previews():
    """One participant's fixations, previewed and then built: the plan, the
    preview, the status and the download."""
    at = _export_view()
    at.multiselect(key=editor_key(at, "filter_participants")).set_value(["l7_183"])
    at.pills(key=editor_key(at, "bulk_export_figfmts")).set_value([])
    at.pills(key=editor_key(at, "bulk_export_tabular")).set_value(["Fixations"])
    at.multiselect(key=editor_key(at, "bulk_export_screens")).set_value(["Paragraph"])
    at.run()
    assert not at.exception, at.exception
    at.session_state["bulk_export_contents"] = True
    at.run()
    assert not at.exception, at.exception
    write_snapshot("export-bundle-planned", _stable(snapshot(at)))
    next(b for b in at.button if b.label == "Build export").click()
    at.run()
    assert not at.exception, at.exception
    assert not at.status and not at.progress
    assert sum(note.value.startswith("Ready ·") for note in at.success) == 1
    write_snapshot("export-bundle-built", _stable(snapshot(at)))
    # The whole dataset, ignoring the filters, with the bundle built above.
    at.radio(key=editor_key(at, "bulk_export_scope")).set_value("All")
    at.run()
    assert not at.exception, at.exception
    write_snapshot("export-bundle-whole-dataset", _stable(snapshot(at)))


def test_bundle_progress_counts_finished_readings_once_until_compression():
    def app(compress):
        import streamlit as st

        from scanpath_studio.figures.export_status import (
            ExportStage,
            ExportStatus,
            progress_caption,
        )
        from scanpath_studio.ui.export_ui import ExportIndicator

        report = ExportIndicator(st.empty(), progress_caption).update
        report(ExportStatus(ExportStage.PREPARING, "Preparing…"))
        report(
            ExportStatus(ExportStage.RASTERIZING, "Rendering 11 of 100…", 10, 100, 20.0)
        )
        if compress:
            report(
                ExportStatus(
                    ExportStage.FINALIZING,
                    "Compressing the zip archive…",
                    100,
                    100,
                    180.0,
                )
            )

    drawing = AppTest.from_function(app, args=(False,)).run(timeout=30)
    assert not drawing.exception and not drawing.status
    (bar,) = drawing.progress
    assert bar.value == 10
    assert bar.text == "10/100 done · 0.5/s · 3m 0s left · 20.0s elapsed"

    compressing = AppTest.from_function(app, args=(True,)).run(timeout=30)
    assert not compressing.exception and not compressing.progress
    (spinner,) = compressing.status
    assert spinner.label == "Compressing the zip archive… · 180.0s"


def test_clip_progress_replaces_the_spinner_until_encoding():
    def app(stage):
        import streamlit as st

        from scanpath_studio.figures.export_status import ExportStage, ExportStatus
        from scanpath_studio.ui.export_ui import ExportIndicator
        from scanpath_studio.ui.tabs import _clip_progress_caption

        report = ExportIndicator(st.empty(), _clip_progress_caption).update
        report(ExportStatus(ExportStage.PREPARING, "Preparing…"))
        report(ExportStatus(ExportStage.RASTERIZING, "Drawing", 1, 4, 2.3))
        if stage != "drawing":
            report(ExportStatus(ExportStage.RASTERIZING, "Drawing", 4, 4, 5.1))
            report(ExportStatus(ExportStage.ENCODING_WRITING, "Encoding GIF…"))
        if stage == "failed":
            report(ExportStatus(ExportStage.ERROR, "Animation export failed."))

    drawing = AppTest.from_function(app, args=("drawing",)).run(timeout=30)
    assert not drawing.exception
    assert not drawing.status
    (bar,) = drawing.progress
    assert bar.value == 25
    assert bar.text == "Rendering frame 1/4 · 2.3s"

    encoding = AppTest.from_function(app, args=("encoding",)).run(timeout=30)
    assert not encoding.exception
    assert not encoding.progress
    (spinner,) = encoding.status
    assert spinner.label == "Encoding GIF…"
    assert spinner.state == "running"

    failed = AppTest.from_function(app, args=("failed",)).run(timeout=30)
    assert not failed.exception
    assert not failed.status
    assert not failed.progress


def test_the_replay_clip_renders(monkeypatch):
    """The replay's GIF, rendered by a stand-in for Chrome: the progress, the
    cached clip and its download."""
    from scanpath_studio.figures.export_status import ExportStage, ExportStatus
    from scanpath_studio.ui import tabs

    def render(fig, *, status_callback, **_options):
        status_callback(ExportStatus(ExportStage.RASTERIZING, "Drawing", 1, 4))
        status_callback(ExportStatus(ExportStage.RASTERIZING, "Drawing", 4, 4))
        status_callback(ExportStatus(ExportStage.READY, "Done", 4, 4, 6.7))
        return b"GIF89a" + bytes(2048)

    monkeypatch.setattr(tabs, "export_animation", render)
    at = _export_view()
    at.session_state["single_animate"] = True
    at.session_state["anim_export_format"] = "GIF"
    at.run()
    assert not at.exception, at.exception
    next(b for b in at.button if b.label == "Render GIF").click()
    at.run()
    assert not at.exception, at.exception
    assert not at.progress
    assert not at.status
    ready = "GIF ready · 2 KB · exported in 6.7s"
    assert ready in [note.value for note in at.success]
    write_snapshot("export-replay-rendered", _stable(snapshot(at)))
    at.run()
    assert not at.exception, at.exception
    assert ready in [note.value for note in at.success]
    write_snapshot("export-replay-cached", _stable(snapshot(at)))


#: Scanpath B's row in each state its selector resolves, after the first run.
B_CASES: dict[str, dict] = {
    "b_other_dataset": {**COMPARE, "cmp_dataset": SYNTHETIC_SOURCE},
    "b_other_dataset_replay": {**COMPARE, **REPLAY, "cmp_dataset": SYNTHETIC_SOURCE},
    "b_unavailable_dataset": {**COMPARE, "cmp_dataset": "PoTeC"},
    "b_filtered_empty": {**COMPARE, "cmpfilter_participants": ["nobody"]},
    "b_linked": {**COMPARE, "single_compare_step_linked": True},
    "b_sorted": {
        **COMPARE,
        "single_compare_order": TRIAL_SORT_DEFAULT,
        "single_compare_sort_desc": True,
    },
    "b_link_unknown": {
        **COMPARE,
        "_pending_compare": {"participant_id": "nobody", "trial_id": "none"},
    },
}


@pytest.mark.parametrize("name", list(B_CASES))
def test_bs_row_draws_in_every_state(name):
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    at.session_state["ui_mode"] = "full"
    for key, value in B_CASES[name].items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    write_snapshot(f"export-{name}", _stable(snapshot(at)))


def test_bs_picker_follows_links_steps_and_its_remembered_reading():
    """B restored by a link, stepped (alone and with A), and read back from
    the identity the recovery cache stores as a list."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    at.session_state["ui_mode"] = "full"
    for key, value in COMPARE.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception, at.exception
    candidates = at.session_state["_compare_options_snapshot"]
    _, participant, trial = candidates[3]
    at.session_state["_pending_compare"] = {
        "participant_id": participant,
        "trial_id": trial,
    }
    at.run()
    assert not at.exception, at.exception
    write_snapshot("export-b-linked-reading", _stable(snapshot(at)))
    at.button(key="single_compare_next").click()
    at.run()
    assert not at.exception, at.exception
    write_snapshot("export-b-stepped", _stable(snapshot(at)))
    at.session_state["single_compare_step_linked"] = True
    at.run()
    at.button(key="single_compare_prev").click()
    at.run()
    assert not at.exception, at.exception
    write_snapshot("export-b-stepped-with-a", _stable(snapshot(at)))
    _, participant, trial = candidates[5]
    at.session_state["_compare_selected_identity"] = [participant, trial]
    at.run()
    assert not at.exception, at.exception
    write_snapshot("export-b-remembered", _stable(snapshot(at)))
