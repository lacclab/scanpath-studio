"""Human-readable labels are not the identities of points or export files."""

from __future__ import annotations

from scanpath_studio import api
from scanpath_studio.dataio import synthetic
from scanpath_studio.figures import panel_proof, plots, publication
from scanpath_studio.figures.export_retry import UnitRetry
from scanpath_studio.figures.export_status import FigureArtifact
from scanpath_studio.ui import data_panel


def test_trace_layers_and_print_proof_survive_legend_changes():
    words, fixations = synthetic.load_synthetic_data()
    a = str(fixations.participant_id.iloc[0]), str(fixations.trial_id.iloc[0])
    fig = api.compare_scanpaths(
        words,
        fixations,
        a,
        a,
        fixation_symbol="heart",
        show_fixation_index=True,
        show_heatmap=True,
        show_text=True,
        layout="side_by_side",
        show_legend=False,
    )
    letters = panel_proof.describe(fig, 170)["label_points"]
    assert "Stimulus words" in letters and "Fixation labels" in letters
    layers = [plots._trace_layer(trace) for trace in fig.data]
    assert {"heatmap", "labels", "fixations", "saccades"} <= set(layers)
    for trace in fig.data:
        assert trace.meta is not None
        trace.name = "Raw gaze" if plots._trace_layer(trace) == "labels" else "words"
    assert panel_proof.describe(fig, 170)["label_points"] == letters
    assert [plots._trace_layer(trace) for trace in fig.data] == layers


def test_duplicate_order_keys_still_select_the_right_visible_marker():
    words, fixations = synthetic.load_synthetic_data()
    fixations.loc[fixations.index[:2], "order_in_trial"] = 1
    fixations.loc[fixations.index[0], "duration_ms"] = 10
    figure = api.plot_scanpath(
        words,
        fixations,
        str(fixations.participant_id.iloc[0]),
        str(fixations.trial_id.iloc[0]),
        fixation_flags={"short": {"mode": "Hide", "threshold_ms": 20}},
    )
    table = data_panel.fixation_table(fixations, words)
    keys = data_panel._fixation_orders(table)
    assert keys[0] != keys[1]
    visible = next(
        t
        for t in figure.data
        if isinstance(t.meta, dict) and "publication_event" in t.meta
    )
    assert keys[0] not in visible.meta["publication_event"]
    assert visible.meta["publication_event"][0] == keys[1]
    assert visible.x[0] == fixations.x.iloc[1]


def test_replay_page_geometry_does_not_depend_on_plotly_button_names():
    words, fixations = synthetic.load_synthetic_data()
    fig = api.animate_scanpath(
        words,
        fixations,
        str(fixations.participant_id.iloc[0]),
        str(fixations.trial_id.iloc[0]),
        title="Reading",
    )
    dimensions = plots.replay_page_box(fig)
    fig.layout.updatemenus[0].buttons[0].name = "démarrer"
    assert plots.replay_page_box(fig) == dimensions
    replay = plots.replay_page(fig)
    assert replay is not None
    page, _ = replay
    assert page["layout"]["height"] == dimensions[1]


def test_export_layer_inventory_ignores_punctuation_in_paths():
    layer = FigureArtifact("fixations")
    path = "P · B/layer:word_boxes - figure.png"
    retry = UnitRetry(
        [
            {
                "artifact": layer.inventory_name,
                "format": "png",
                "path": path,
                "status": "failed",
            },
            {
                "artifact": layer.inventory_name,
                "format": "pdf",
                "path": "other.file.pdf",
                "status": "written",
            },
        ]
    )
    assert retry.layer_names == {"fixations"}
    assert retry.paths[layer.path_key, "png"] == path
    assert retry.wants(layer, "png") and not retry.wants(layer, "pdf")


def test_snapshot_reuses_the_same_artwork_only():
    def capture(label, stamp):
        return publication.source(
            {"data": [{"name": label, "x": [0], "y": [1]}]},
            "Trial",
            settings={"exported_at": stamp},
        )["id"]

    assert capture("A", "today") == capture("A", "tomorrow")
    assert capture("A", "today") != capture("B", "today")


def test_rewording_an_overlay_warning_keeps_the_text_identifiers(monkeypatch):
    from unittest.mock import MagicMock

    from scanpath_studio.figures import overlay
    from scanpath_studio.ui import tabs

    words, fixes = synthetic.load_synthetic_data()
    ctx, figure = MagicMock(), MagicMock()
    ctx.compare.mode = tabs.Mode.COMPARISON
    ctx.compare.selection.extra_metas = []
    ctx.compare.meta = {
        "words": words.assign(text_id="second"),
        "fixations": fixes.assign(text_id="second"),
    }
    ctx.trial.reading.words = words.assign(text_id="first")
    ctx.trial.reading.fixations = fixes.assign(text_id="first")
    figure.compare.layout = "overlay"
    figure.base.fields = ("x", "y")
    monkeypatch.setattr(
        overlay, "warning_text", lambda *args, **kwargs: "Reworded warning."
    )
    tabs._overlay_warning(ctx, figure)
    banner = ctx.selection.layout.plot_notes_slot.container.return_value
    message = banner.warning.call_args.args[0]
    assert "Reworded warning." in message and "first" in message and "second" in message


def test_visual_angle_requires_all_measurements_including_the_canvas():
    from scanpath_studio.dataio.experimental_setup import Provenance, SetupSnapshot

    known = SetupSnapshot(
        screen_provenance=Provenance.MEASURED,
        geometry_provenance=Provenance.MEASURED,
        viewing_distance_provenance=Provenance.MEASURED,
    )
    assert known.measured_px_per_degree is not None
    for key in [
        "canvas_width",
        "monitor_width_mm",
        "viewing_distance_mm",
        "viewing_distance_provenance",
    ]:
        stored = known.to_dict()
        stored.pop(key)
        restored = SetupSnapshot.from_dict(stored)
        assert restored.measured_px_per_degree is None
    estimated = SetupSnapshot(
        screen_provenance=Provenance.ESTIMATED,
        geometry_provenance=Provenance.MEASURED,
        viewing_distance_provenance=Provenance.MEASURED,
    )
    assert estimated.measured_px_per_degree is None
    assert estimated.px_per_degree == known.px_per_degree


def test_word_rectangles_stay_separate_in_the_plot_panel_and_print_editor():
    import plotly.graph_objects as go

    from scanpath_studio.figures import overlay

    words, _ = synthetic.load_synthetic_data()
    words = words.iloc[:1].assign(
        x=0, y=0, width=30, height=10, word_rectangles="[[0,0,10,10],[20,0,30,10]]"
    )
    outlines = plots.build_word_boxes(words)
    assert [(r["x0"], r["x1"]) for r in outlines] == [(0, 10), (20, 30)]
    assert data_panel.aoi_boxes(words) == [[0, 0, 10, 10, 20, 0, 30, 10]]
    figure = go.Figure()
    tints = plots._draw_word_value_heatmap(
        figure,
        words,
        [110],
        plots.FigureSettings(
            canvas_width=800,
            canvas_height=600,
            base_font_size=12,
            show_heatmap_colorbar=True,
        ),
        plots._WordMeasure("Dwell", "ms"),
    )
    assert [(r["x0"], r["x1"]) for r in tints] == [(0, 10), (20, 30)]
    assert tints[0]["fillcolor"] == tints[1]["fillcolor"]
    assert figure.data[0].meta["publication_heatmap"]["values"] == [110, 110]
    hull = words.drop(columns="word_rectangles")
    assert overlay.mismatch([(words, None), (hull, None)]) is overlay.Mismatch.POSITIONS


def test_publication_recognizes_a_renamed_trace_even_without_fixation_metadata():
    import plotly.graph_objects as go

    trace = go.Scatter(
        x=[1],
        y=[2],
        name="Samples",
        meta={"scanpath_layer": "raw_gaze", "scanpath_role": "sample"},
    )
    assert api.publication_figure(go.Figure(trace))["sources"][0]["kind"] == "scanpath"
