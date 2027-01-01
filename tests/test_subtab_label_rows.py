"""The Scanpath subtabs read `label | field`, not label-above.

The sibling [`test_rail_label_rows.py`](test_rail_label_rows.py) pins the row
itself (key + label + collapsed visibility + the folded-in tooltip). What is
pinned here is *reach*: the row lives in :mod:`scanpath_studio.ui.fields` so the
three modules that render these subtabs — `annotations`, `export`, `url_state` —
can use it, and `controls` (which imports two of them, and so cannot be imported
back) delegates to the same code.

So these cover what a rendered page would not show: that each subtab field
still carries its real label and key while hiding them. `controls`' own rows,
drawn through the shared code, are rendered by the sibling file.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.proto.LabelVisibility_pb2 import LabelVisibility

from scanpath_studio.shared.icons import ICONS
from scanpath_studio.ui.annotations_ui import widget_slug
from tests.conftest import editor_key

_SLUG = widget_slug("p1", "t1")

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

COLLAPSED = LabelVisibility.LabelVisibilityOptions.COLLAPSED


def _labels(at) -> list[str]:
    """Every row label rendered this run, as raw markdown."""
    return [m.value for m in at.markdown if "sps-flabel" in (m.value or "")]


class TestSharedPrimitive:
    """`controls` and the subtabs draw the same row, at two widths."""

    def test_a_panel_row_is_wider_than_a_rail_row(self):
        """The two widths are the point of having two entry points.

        The rail lives in a ~28rem popover and the subtabs are 4/5 of the page,
        so one shared share would either crush the rail's fields or spend a
        quarter of a full-width panel on its titles.
        """
        from scanpath_studio.ui import fields

        assert fields.PANEL_LABEL_W < fields.NARROW_LABEL_W

    def test_panel_field_can_be_pushed_back_to_the_narrow_width(self):
        """`panel_field` sets a default, not a policy — a side column overrides."""

        def app():
            import streamlit as st

            from scanpath_studio.ui.fields import NARROW_LABEL_W, panel_field

            panel_field(
                st,
                "selectbox",
                "Comparison column",
                options=["a"],
                key="k",
                label_width=NARROW_LABEL_W,
            )

        at = AppTest.from_function(app).run(timeout=30)
        assert not at.exception, at.exception
        assert ">Comparison column</span>" in _labels(at)[0]


class TestConvertedFields:
    """One representative field per module that renders a subtab."""

    def test_the_annotations_editor_keeps_its_keys_and_labels(self):
        """The keys are the annotation store's own; the labels are AppTest's."""

        def app():
            from scanpath_studio.ui.annotations_ui import render_trial_annotations

            render_trial_annotations("p1", "t1", bare=True)

        at = AppTest.from_function(app).run(timeout=30)
        assert not at.exception, at.exception

        tags = at.multiselect(key="annotrial_tags_" + _SLUG)
        assert tags.label == "Tags"
        assert tags.proto.label_visibility.value == COLLAPSED

        note = at.text_area(key="annotrial_note_" + _SLUG)
        assert note.label == "Notes"
        assert note.proto.label_visibility.value == COLLAPSED

        add_tag = at.text_input(key="annotrial_newtag_" + _SLUG)
        assert add_tag.placeholder == "Type a tag and press Enter"
        assert "Review" in tags.options
        add_tag.set_value("Check timing").run()
        tags = at.multiselect(key="annotrial_tags_" + _SLUG)
        assert not tags.disabled
        assert tags.value == ["Check timing"]
        assert at.text_input(key="annotrial_newtag_" + _SLUG).value == ""
        assert add_tag.proto.label_visibility.value == COLLAPSED

        rendered = _labels(at)
        assert any(">Tags</span>" in label for label in rendered)
        assert any(">Notes</span>" in label for label in rendered)

    def test_annotation_scope_identifies_the_target_before_editing(self):
        def app():
            from scanpath_studio.ui.annotations_ui import render_trial_annotations

            render_trial_annotations("p1", "t1", screen_id="Title", bare=True)

        at = AppTest.from_function(app).run()
        assert not at.exception
        assert any(
            "Participant **p1** · Trial **t1**" in c.value and "whole trial" in c.value
            for c in at.caption
        )
        at.radio[0].set_value("This screen").run()
        assert not at.exception
        assert any("Screen **Title** only" in c.value for c in at.caption)
        assert any(
            "Trial filters ignore screen annotations" in c.value for c in at.caption
        )

    def test_a_shortened_title_keeps_the_full_label_and_says_so_on_hover(self):
        """`display` shortens what is *drawn*, never the accessible name.

        The star checkbox's label is a sentence, and the title column is one
        ellipsized line — so the column carries "⭐ Star" and the widget
        keeps "⭐ Star this trial" for the store, for AppTest and for
        a screen reader.
        """

        def app():
            from scanpath_studio.ui.annotations_ui import render_trial_annotations

            render_trial_annotations("p1", "t1", bare=True)

        at = AppTest.from_function(app).run(timeout=30)
        star = at.checkbox(key="annotrial_star_" + _SLUG)
        assert star.label == "Star this trial"
        assert star.proto.label_visibility.value == COLLAPSED

        (drawn,) = [label for label in _labels(at) if "Star" in label]
        assert f">{ICONS['favorite']} Star</span>" in drawn
        assert "data-tip" in drawn, "the shortened title must carry its help"

    def test_star_marker_updates_in_the_same_rerun(self):
        """The picker is built before the annotation panel in the real app."""

        def app():
            import streamlit as st

            from scanpath_studio.ui.annotations_ui import render_trial_annotations
            from scanpath_studio.ui.trial_picker import annotation_markers

            st.selectbox(
                "Trial",
                ["t1"],
                key="picker",
                format_func=lambda trial: (
                    f"{annotation_markers('p1', trial)} {trial}".strip()
                ),
            )
            render_trial_annotations("p1", "t1", bare=True)

        at = AppTest.from_function(app).run(timeout=30)
        at.checkbox(key="annotrial_star_" + _SLUG).check()
        at.run(timeout=30)

        assert at.selectbox(key="picker").options == ["★ t1"]

    def test_the_export_options_render_as_rows(self):
        """`render_export_options` is handed `st`; the rows go through it."""

        def app():
            import pandas as pd

            from scanpath_studio.ui.export_ui import render_export_options

            combos = pd.DataFrame(
                {"participant_id": ["p1"], "trial_id": ["t1"], "text_id": ["x1"]}
            )
            render_export_options(__import__("streamlit"), combos, key_prefix="bulk")

        at = AppTest.from_function(app).run(timeout=30)
        assert not at.exception, at.exception

        scope = at.radio(key=editor_key(at, "bulk_scope"))
        assert scope.label == "Trials to include"
        assert scope.proto.label_visibility.value == COLLAPSED

        assert "This trial" in scope.options

        rendered = _labels(at)
        for title in ("Formats", "Layers as separate files"):
            assert any(f">{title}</span>" in label for label in rendered), title
        assert not any(">Trials to include</span>" in label for label in rendered), (
            "the section heading is the only visible scope label"
        )
        headings = " ".join(m.value for m in at.markdown)
        scope_heading = next(
            m for m in at.markdown if m.value == "### Trials to include"
        )
        assert "Trial filters apply" in scope_heading.proto.help
        assert "screen selection" not in scope_heading.proto.help
        assert "### Figures" in headings
        assert "### File naming" in headings
        assert [p for p in at.get("popover") if p.proto.popover.label == "Placeholders"]
        assert not [e for e in at.expander if e.label == "Available fields"]

    def test_every_converted_widget_hides_its_own_label(self):
        """A row that forgot `label_visibility` prints its title twice."""

        def app():
            import pandas as pd

            from scanpath_studio.ui.export_ui import render_export_options

            combos = pd.DataFrame(
                {"participant_id": ["p1"], "trial_id": ["t1"], "text_id": ["x1"]}
            )
            render_export_options(__import__("streamlit"), combos, key_prefix="bulk")

        at = AppTest.from_function(app).run(timeout=30)
        widgets = [
            *at.radio,
            *at.selectbox,
            *at.multiselect,
            *at.text_input,
            *at.number_input,
        ]
        assert widgets, "the panel rendered no widgets to check"
        for widget in widgets:
            assert widget.proto.label_visibility.value == COLLAPSED, widget.label


def test_share_widget_has_one_refresh_and_copy_action(monkeypatch):
    """Refresh and copy are one browser gesture, not two separate buttons."""
    from scanpath_studio.ui import url_state

    rendered = {}

    def capture(
        html: str, *, height: int, alt: str | None = None, focusable: bool = False
    ) -> None:
        rendered.update(html=html, height=height, alt=alt, focusable=focusable)

    monkeypatch.setattr(url_state, "embed_html_iframe", capture)
    url_state._render_share_link_widget("source=demo")

    assert rendered["html"].count('id="sps-share-action"') == 1
    assert rendered["html"].count("Copy link") == 1
    # The only other button shows the whole link; it copies nothing.
    assert rendered["html"].count("<button") == 2
    assert 'id="sps-share-expand"' in rendered["html"]
    assert rendered["height"] == 76
    assert rendered["focusable"], "the Copy button must be reachable by Tab"


def test_the_share_link_frame_can_grow_and_shrink_back(monkeypatch):
    """Show full link grows the frame, so its container must not keep the
    embedded height (the open box would cover the note below), and the closed
    frame needs that height from the stylesheet instead."""
    from scanpath_studio.ui import styles, url_state

    frames = []
    monkeypatch.setattr(
        url_state, "embed_html_iframe", lambda html, **kwargs: frames.append(kwargs)
    )
    url_state._render_share_link_widget("source=demo")

    source = Path(styles.__file__).read_text(encoding="utf-8")
    frame = f'iframe[title="{frames[0]["alt"]}"]'
    assert f"has(> {frame}) {{\n        height: auto !important;" in source
    assert f"{frame} {{height: {frames[0]['height']}px;}}" in source
