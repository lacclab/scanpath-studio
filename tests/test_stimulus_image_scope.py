"""An upload replaces one screen. A bundle resolves every other screen normally."""

from __future__ import annotations

from base64 import b64decode
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from scanpath_studio import api
from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
from scanpath_studio.figures import export, plots
from scanpath_studio.ui import controls, data_source, export_ui
from scanpath_studio.ui.trial_picker import build_combo_options_for, combo_source
from tests.conftest import APP_SCRIPT, editor_key

_IMAGE = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jFOQAAAAASUVORK5CYII="
_URI = f"data:image/png;base64,{_IMAGE}"
_HTML = export.ExportOptions(include_png=False, include_svg=False, include_html=True)


def test_upload_stays_on_its_original_screen_when_navigating():
    words, fixations = make_multipart_synthetic_data()
    app = AppTest.from_file(APP_SCRIPT, default_timeout=90)
    app.session_state["_datasets"] = {
        "Study": {"words": words, "fixations": fixations, "raw_gaze": pd.DataFrame()}
    }
    app.session_state["data_source_choice"] = "Study"
    app.session_state["plot_menu_stim"] = True
    app.run()
    assert not app.exception
    app.file_uploader(key="global_stimulus_image_upload").upload(
        "page.png", b64decode(_IMAGE), "image/png"
    ).run()
    app.checkbox(key=editor_key(app, "global_show_stimulus_image")).check().run()
    assert app.session_state["_stimulus_image_upload_uri"] == _URI
    for screen, expected in (("question", None), ("intro", _URI)):
        app.session_state["single_screen_id"] = screen
        app.run()
        assert not app.exception
        assert app.session_state["_share_selection"]["screen_id"] == screen
        assert app.session_state["_stimulus_image_upload_uri"] == expected


def test_export_uses_the_uploaded_page_only_for_the_selected_reader_trial_and_screen(
    monkeypatch, tmp_path
):
    from PIL import Image

    image = tmp_path / "recording.png"
    Image.new("RGB", (18, 12), "navy").save(image)
    words, fixations = make_multipart_synthetic_data()
    words = pd.concat([words, words.assign(participant_id="other")], ignore_index=True)
    fixations = pd.concat(
        [fixations, fixations.assign(participant_id="other")], ignore_index=True
    )
    words = words.assign(image_path=str(image), image_x=11, image_y=17)
    state = {
        "data_source_choice": "Study",
        "_share_selection": {
            "participant_id": "synthetic",
            "trial_id": "multipart_demo",
            "screen_id": "intro",
        },
        "global_stimulus_image_upload": SimpleNamespace(
            file_id="1", name="page.png", getvalue=lambda: b64decode(_IMAGE)
        ),
    }
    monkeypatch.setattr(st, "session_state", state)
    controls._replace_uploaded_image(data_source.image_target())
    state["_share_selection"]["screen_id"] = "question"
    settings = export_ui.bundle_figure_settings(
        {
            "show_stimulus_image": True,
            "show_fix": True,
            "show_labels": True,
            "stimulus_image_scale": 0.5,
            "stimulus_image_offset_x": 7,
            "stimulus_image_offset_y": -3,
        },
        line_spacing=1,
        scale_text_to_boxes=True,
    )
    assert settings["stimulus_image_upload_target"] == (
        "synthetic",
        "multipart_demo",
        "intro",
    )
    request = export.ExportRequest(
        build_combo_options_for(combo_source(fixations, words, composite_cols=()))[0],
        words,
        fixations,
        canvas_width=640,
        canvas_height=480,
        base_font_size=16,
        font_family="Arial",
        x_field="x",
        y_field="y",
        settings=settings,
        stimulus_image_resolver=plots.reading_stimulus_image,
    )
    pages = []
    original = export.make_scanpath_figure

    def capture(*args, **kwargs):
        fig = original(*args, **kwargs)
        (page,) = fig.layout.images
        pages.append((page.source, page.sizex, page.sizey, page.x, page.y))
        return fig

    monkeypatch.setattr(export, "make_scanpath_figure", capture)
    archive, progress = export.bulk_export(request, _HTML)
    assert not progress.errors
    assert progress.missing_stimulus_images == 0
    assert pages.count((_URI, 320, 240, 7, -3)) == 1
    assert [page[1:] for page in pages if page[0] != _URI] == [(9, 6, 18, 14)] * 3
    assert isinstance(archive, bytes)
    with ZipFile(BytesIO(archive)) as zipfile:
        for name in zipfile.namelist():
            if name.endswith(".json"):
                assert _IMAGE.encode() not in zipfile.read(name)
    state["data_source_choice"] = "Unrelated"
    assert data_source.uploaded_stimulus() is None


def test_unreadable_page_does_not_stop_the_bundle(tmp_path):
    words, fixations = make_multipart_synthetic_data()
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR")
    assert plots.png_pixel_size(str(broken)) is None
    with pytest.warns(
        UserWarning, match="No readable stimulus image for 2 exported screens"
    ):
        api.export_bundle(
            words.assign(image_path=str(broken)),
            fixations,
            tmp_path / "pages.zip",
            options=_HTML,
            show_stimulus_image=True,
        )
