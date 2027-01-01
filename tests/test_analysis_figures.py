"""Structural smoke tests for the Corpus Analysis figure builders.

One test per figure the Corpus Analysis view can draw, each built from the
bundled OneStop demo through the real ``aggregation.py`` helper that feeds it in
``tabs.py`` — so a change that breaks the aggregation→figure contract fails here
rather than in the browser. Assertions are structural (trace count and type,
axis/colorbar titles, bar counts derived from the input frame), not pixel
snapshots. The aggregation values themselves are pinned in
``tests/test_aggregation.py``.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from scanpath_studio.analysis.aggregation import (
    MEASURES,
    available_features,
    cohort_word_profile,
    ensure_fixation_enrichment,
    group_word_difference,
    landing_positions,
    metric_by_trial_index,
    paired_group_summary,
    per_participant_trend,
    per_reader_word_measure,
    progressive_regressive_counts,
    reader_vs_cohort_values,
    saccade_vs_duration,
    two_group_word_profiles,
    word_box_aggregate,
    word_measure_vs_feature,
    word_rate_profile,
)
from scanpath_studio.dataio.data import (
    correct_word_id_offset,
    derive_trial_index,
    load_sample_data,
    normalize,
)
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.figures import corpus_figures, plots
from scanpath_studio.figures.figure_style import DEFAULT_MARKER_SIZE_RANGE
from tests.conftest import infer_fixation_schema, infer_word_schema

# Canvas/font args every analysis builder takes.
_FW = dict(canvas_width=700, base_font_size=12, font_family="Arial")

_TFD = MEASURES["tfd"]
_FIX_DUR = MEASURES["fix_dur"]
_SACC = MEASURES["sacc_amp"]


@pytest.fixture(scope="module")
def demo():
    """The bundled demo's Paragraph screens, normalized once, plus the
    text/reader each view uses.

    Each demo reading spans several screens, and a per-text view of a frame with
    screens scopes to one (the first, when none is named); these views are about
    the paragraph, so it is the only screen left."""
    words_raw, fixations_raw = load_sample_data()
    words = normalize(TableKind.WORDS, words_raw, infer_word_schema(words_raw)).frame
    fixations = normalize(
        TableKind.FIXATIONS, fixations_raw, infer_fixation_schema(fixations_raw)
    ).frame
    words = words[words["screen_id"] == "Paragraph"]
    fixations = fixations[fixations["screen_id"] == "Paragraph"]
    fixations = ensure_fixation_enrichment(fixations)
    text_col = next(
        c
        for c in ("unique_text_id", "text_id", "unique_paragraph_id")
        if c in words.columns
    )
    text_id = words[text_col].iloc[0]
    participant = fixations["participant_id"].iloc[0]
    # `per_reader_word_measure` sorts its rows by participant, so the panel /
    # row order downstream is the sorted reader list.
    readers = sorted(
        str(p)
        for p in pd.unique(words.loc[words[text_col] == text_id, "participant_id"])
    )
    assert len(readers) >= 2, "the demo text needs several readers for these views"
    return SimpleNamespace(
        words=words,
        fixations=fixations,
        text_col=text_col,
        text_id=text_id,
        participant=participant,
        readers=readers,
    )


class TestTrendFigures:
    """The trial-index trend (``metric_by_trial_index``)."""

    def test_trend_figure_band_and_line(self, demo):
        fx = demo.fixations.assign(trial_index=derive_trial_index(demo.fixations))
        df = metric_by_trial_index(fx, "duration_ms")
        assert not df.empty
        fig = corpus_figures.make_trend_figure(
            df,
            x_col="trial_index",
            y_label="Fixation duration (ms)",
            title="Duration by trial index",
            **_FW,
        )
        # Exactly two traces: the ±SEM envelope, then the line on top of it.
        assert [t.type for t in fig.data] == ["scatter", "scatter"]
        band, line = fig.data
        assert band.fill == "toself" and band.showlegend is False
        assert len(band.x) == 2 * len(df)  # forward then reversed
        assert line.mode == "lines+markers"
        assert list(line.x) == list(df["trial_index"])
        assert fig.layout.xaxis.title.text == "Trial index"
        assert fig.layout.yaxis.title.text == "Fixation duration (ms)"

    def test_the_trend_breaks_at_a_filtered_out_trial(self):
        """No segment, and no band, crosses a missing trial."""
        df = pd.DataFrame(
            {
                "trial_index": [1, 2, 5, 6],
                "value": [10.0, 12.0, 11.0, 9.0],
                "sem": [1.0, 1.0, 1.0, 1.0],
            }
        )
        fig = corpus_figures.make_trend_figure(
            df,
            x_col="trial_index",
            x_label="Trial order (TRIAL_INDEX)",
            y_label="ms",
            title="t",
            break_gaps=True,
            **_FW,
        )
        band, line = fig.data
        assert list(line.x) == [1, 2, None, 5, 6]
        assert list(band.x) == [1, 2, 2, 1, None, 5, 6, 6, 5]
        assert fig.layout.xaxis.title.text == "Trial order (TRIAL_INDEX)"
        # Non-integer positions (time, fractions) are never broken.
        assert corpus_figures.break_at_gaps([0.5, 3.5], [1, 2]) == ([0.5, 3.5], [1, 2])

    def test_the_trial_order_axis_names_its_column(self, demo):
        """The demo carries two index columns that disagree, so the axis names one."""
        from scanpath_studio.dataio.data import trial_order_label

        assert trial_order_label(demo.fixations) == "Trial order (trial_index)"
        no_index = demo.fixations.drop(
            columns=[c for c in ("trial_index", "TRIAL_INDEX") if c in demo.fixations]
        )
        assert trial_order_label(no_index) == "Trial order (by fixation time)"

    def test_per_participant_lines_overlay_the_trend(self, demo):
        """The Groups subtab's "Per-reader behind" overlay."""
        fx = demo.fixations.assign(trial_index=derive_trial_index(demo.fixations))
        fig = corpus_figures.make_trend_figure(
            metric_by_trial_index(fx, "duration_ms"),
            x_col="trial_index",
            y_label="Fixation duration (ms)",
            title="Duration by trial index",
            **_FW,
        )
        per = per_participant_trend(fx, "duration_ms")
        readers = sorted(str(p) for p in pd.unique(per["participant_id"]))
        assert readers == sorted(
            str(p) for p in pd.unique(demo.fixations["participant_id"])
        )
        for rdr, grp in per.groupby("participant_id"):
            fig.add_scatter(x=grp["trial_index"], y=grp["value"], mode="lines")
        # Band + cohort line + one faint line per reader.
        assert len(fig.data) == 2 + len(readers)

    @pytest.mark.parametrize("ordered", [False, True])
    def test_the_corpus_trend_leaves_its_frame_and_adds_a_line_per_reader(
        self, demo, monkeypatch, ordered
    ):
        from scanpath_studio.ui import corpus_tab

        captions = []
        monkeypatch.setattr(corpus_tab.st, "caption", captions.append)
        # The demo records its trial order; without those columns the order is
        # inferred, and the trend says so.
        fx = demo.fixations.drop(
            columns=["trial_index", "TRIAL_INDEX"], errors="ignore"
        )
        if ordered:
            fx = fx.assign(trial_index=derive_trial_index(fx))
        columns = list(fx.columns)
        df, chart = corpus_tab._trial_order_trend(
            fx,
            corpus_tab._MeasureChoice(_FIX_DUR, "mean"),
            of="All",
            fonts=_FW,
            readers=True,
        )
        fig = chart.draw()
        assert list(fx.columns) == columns
        assert len(captions) == (0 if ordered else 1)
        n_readers = fx["participant_id"].nunique()
        assert not df.empty
        assert len(fig.data) == 2 + n_readers
        assert all(t.showlegend is False for t in fig.data[2:])


class TestPerTextFigures:
    def test_small_multiples_one_panel_per_reader(self, demo):
        per = per_reader_word_measure(demo.words, demo.text_col, demo.text_id, _TFD)
        cohort = cohort_word_profile(demo.words, demo.text_col, demo.text_id, _TFD)[
            ["word_id", "value"]
        ]
        n = len(demo.readers)
        fig = corpus_figures.make_small_multiples_figure(
            per, measure_label=_TFD.axis_label, cohort=cohort, **_FW
        )
        # Per panel: the faint cohort overlay, then that reader's profile.
        assert len(fig.data) == 2 * n
        assert [t.name for t in fig.data[1::2]] == demo.readers
        assert all(t.name == "Cohort mean" for t in fig.data[0::2])
        # The cohort overlay is legended once, not once per panel.
        assert sum(bool(t.showlegend) for t in fig.data[0::2]) == 1
        # Reading order is on the bottom panel's axis only.
        assert fig.layout[f"xaxis{n}"].title.text == "Word (reading order)"
        assert _TFD.axis_label in fig.layout.title.text

    def test_small_multiples_reports_the_panel_cap(self, demo):
        per = per_reader_word_measure(demo.words, demo.text_col, demo.text_id, _TFD)
        fig = corpus_figures.make_small_multiples_figure(
            per, measure_label=_TFD.axis_label, max_panels=1, **_FW
        )
        assert len(fig.data) == 1  # no cohort overlay → one trace per panel
        assert f"showing 1 of {len(demo.readers)} participants" in fig.layout.title.text

    def test_word_matrix_heatmap(self, demo):
        per = per_reader_word_measure(demo.words, demo.text_col, demo.text_id, _TFD)
        n_words = per["word_id"].nunique()
        fig = corpus_figures.make_word_matrix_heatmap(
            per, row_col="participant_id", measure_label=_TFD.axis_label, **_FW
        )
        assert [t.type for t in fig.data] == ["heatmap"]
        hm = fig.data[0]
        assert np.asarray(hm.z).shape == (len(demo.readers), n_words)
        assert set(hm.y) == set(demo.readers)
        assert hm.colorbar.title.text == _TFD.axis_label
        assert fig.layout.xaxis.title.text == "Word (reading order)"
        # Readers read top-to-bottom, so the y axis is flipped.
        assert fig.layout.yaxis.autorange == "reversed"

    @pytest.mark.parametrize("agg", ["mean", "median", "sum"])
    @pytest.mark.parametrize("row", ["participant_id", "group"])
    def test_matrix_keeps_missing_words_and_readers_separate_from_zero(self, agg, row):
        words = pd.DataFrame(
            {
                "text_id": "A",
                "participant_id": ["a"] * 6 + ["b"] * 3,
                "trial_id": ["1"] * 3 + ["2"] * 3 + ["1"] * 3,
                "word_id": [9, 10, 12] * 3,
                "text": ["between", "the", "paw"] * 3,
                _TFD.column: pd.array([166, None, 0] + [None] * 6, dtype="Int64"),
            }
        )
        if row == "participant_id":
            data = per_reader_word_measure(
                words, "text_id", "A", _TFD, agg=agg, keep_missing=True
            )
        else:
            data = two_group_word_profiles(
                words,
                "text_id",
                "A",
                _TFD,
                agg=agg,
                spec_a={"participant_id": ["a"]},
                spec_b={"participant_id": ["b"]},
            )
        assert len(data) == 6
        assert data.loc[data.word_id == 10, "value"].isna().all()
        fig = corpus_figures.make_word_matrix_heatmap(
            data, row_col=row, measure_label=_TFD.axis_label, **_FW
        )
        heatmap = fig.data[0]
        assert list(heatmap.x) == [9, 10, 12]
        assert fig.layout.xaxis.type == "category"
        assert heatmap.hoverongaps is False
        np.testing.assert_allclose(
            heatmap.z, [[166, np.nan, 0], [np.nan, np.nan, np.nan]]
        )

    def test_word_matrix_heatmap_row_order(self, demo):
        per = per_reader_word_measure(demo.words, demo.text_col, demo.text_id, _TFD)
        pinned = list(reversed(demo.readers))
        fig = corpus_figures.make_word_matrix_heatmap(
            per,
            row_col="participant_id",
            measure_label=_TFD.axis_label,
            row_order=pinned,
            **_FW,
        )
        assert list(fig.data[0].y) == pinned

    def test_word_profile_names_the_text_and_keeps_units_on_the_axis(self, demo):
        prof = cohort_word_profile(demo.words, demo.text_col, demo.text_id, _TFD)
        fig = corpus_figures.make_word_profile_figure(
            {"Cohort": prof},
            measure_label=_TFD.axis_label,
            subject="Text <A> · Title",
            **_FW,
        )
        assert fig.layout.title.text.startswith("Text &lt;A&gt; · Title")
        assert "Mean across participants" in fig.layout.title.text
        assert _TFD.axis_label not in fig.layout.title.text
        assert fig.layout.yaxis.title.text == _TFD.axis_label

    def test_named_profile_keeps_the_single_reader_warning(self, demo):
        prof = cohort_word_profile(demo.words, demo.text_col, demo.text_id, _TFD)
        fig = corpus_figures.make_word_profile_figure(
            {"Cohort": prof.assign(n=1)},
            measure_label=_TFD.axis_label,
            subject="Text A · Title",
            **_FW,
        )
        assert fig.layout.title.text.startswith("Text A · Title")
        assert "spread unavailable" in fig.layout.title.text
        assert not any(trace.fill for trace in fig.data)

    def test_profile_names_distinguish_measures_in_saved_work(self, demo, monkeypatch):
        from scanpath_studio.ui import corpus_tab, publication_ui

        names = []
        monkeypatch.setattr(corpus_tab.st, "container", lambda *a, **kw: MagicMock())
        monkeypatch.setattr(corpus_tab.context_menu, "render", lambda *a, **kw: None)
        monkeypatch.setattr(publication_ui, "chart_key", lambda fig: "profile")
        monkeypatch.setattr(
            publication_ui, "render", lambda fig, **kw: names.append(kw["title"])
        )
        prof = cohort_word_profile(demo.words, demo.text_col, demo.text_id, _TFD)
        for measure in ("Duration (ms)", "Fixation count"):
            fig = corpus_figures.make_word_profile_figure(
                {"Cohort": prof}, measure_label=measure, subject="Text <A>", **_FW
            )
            corpus_tab._chart(fig, measure_label=measure)
        assert names[0].startswith("Duration (ms) · Text <A>")
        assert names[1].startswith("Fixation count · Text <A>")

    def test_word_profile_single_and_overlaid(self, demo):
        prof = cohort_word_profile(
            demo.words, demo.text_col, demo.text_id, _TFD, spread="SD"
        )
        fig = corpus_figures.make_word_profile_figure(
            {"Cohort": prof}, measure_label=_TFD.axis_label, spread_label="SD", **_FW
        )
        # Band + mean line; a lone cohort needs no legend.
        assert [t.type for t in fig.data] == ["scatter", "scatter"]
        assert fig.data[0].fill == "toself"
        assert len(fig.data[0].x) == 2 * len(prof)
        assert list(fig.data[1].x) == list(prof.sort_values("word_id")["word_id"])
        assert fig.layout.showlegend is False
        assert "cohort mean, SD band" in fig.layout.title.text
        assert fig.layout.xaxis.title.text == "Word (reading order)"
        assert fig.layout.yaxis.title.text == _TFD.axis_label

        two = corpus_figures.make_word_profile_figure(
            {"A": prof, "B": prof}, measure_label=_TFD.axis_label, **_FW
        )
        assert len(two.data) == 4  # two bands + two lines
        assert [t.name for t in two.data[1::2]] == ["A", "B"]
        assert two.layout.showlegend is True

    def test_word_profile_without_a_band(self, demo):
        prof = cohort_word_profile(demo.words, demo.text_col, demo.text_id, _TFD)
        fig = corpus_figures.make_word_profile_figure(
            {"Cohort": prof[["word_id", "value"]]},
            measure_label=_TFD.axis_label,
            **_FW,
        )
        assert len(fig.data) == 1  # no lo/hi → line only
        assert "band" not in fig.layout.title.text

    def test_feature_scatter_numeric(self, demo):
        feats = available_features(demo.words)
        assert "GPT-2 surprisal" in feats, "the OneStop demo ships surprisal"
        col, categorical = feats["GPT-2 surprisal"]
        assert categorical is False
        df = word_measure_vs_feature(demo.words, demo.text_col, demo.text_id, _TFD, col)
        fig = corpus_figures.make_feature_scatter_figure(
            df,
            measure_label=_TFD.axis_label,
            feature_label="GPT-2 surprisal",
            categorical=False,
            **_FW,
        )
        # Word cloud + the OLS trend line, with Pearson r and n inside the plot.
        assert [t.type for t in fig.data] == ["scatter", "scatter"]
        assert fig.data[0].mode == "markers"
        assert len(fig.data[0].x) == len(df)
        assert fig.data[1].line.dash == "dash"
        (label,) = [
            note
            for note in fig.layout.annotations
            if note.name == corpus_figures.CORRELATION_ANNOTATION
        ]
        assert label.text.startswith("r = ")
        assert label.text.endswith(f"n = {len(df)}")
        assert "r = " not in fig.layout.title.text
        assert fig.layout.xaxis.title.text == "GPT-2 surprisal"
        assert fig.layout.yaxis.title.text == _TFD.axis_label

    def test_feature_scatter_categorical(self, demo):
        col, categorical = available_features(demo.words)["Part of speech"]
        assert categorical is True
        df = word_measure_vs_feature(demo.words, demo.text_col, demo.text_id, _TFD, col)
        cats = sorted(df["feature"].dropna().astype(str).unique())
        fig = corpus_figures.make_feature_scatter_figure(
            df,
            measure_label=_TFD.axis_label,
            feature_label="Part of speech",
            categorical=True,
            **_FW,
        )
        assert all(t.type == "box" for t in fig.data)
        assert [t.name for t in fig.data] == cats  # one box per POS tag, sorted
        assert fig.layout.showlegend is False
        assert fig.layout.xaxis.title.text == "Part of speech"

    def test_word_rate_figure(self, demo):
        rates = word_rate_profile(demo.words, demo.text_col, demo.text_id)
        fig = corpus_figures.make_word_rate_figure(rates, **_FW)
        assert [t.type for t in fig.data] == ["bar", "bar"]
        assert [t.name for t in fig.data] == ["Skip rate", "Regression-in rate"]
        assert len(fig.data[0].x) == len(rates)
        assert fig.layout.barmode == "group"
        assert fig.layout.yaxis.tickformat == ".0%"  # rates read as percentages
        assert fig.layout.xaxis.title.text == "Word (reading order)"

    def test_word_rate_figure_skips_absent_series(self, demo):
        rates = word_rate_profile(demo.words, demo.text_col, demo.text_id)
        fig = corpus_figures.make_word_rate_figure(
            rates.drop(columns=["regression_in_rate"]), **_FW
        )
        assert [t.name for t in fig.data] == ["Skip rate"]

    def test_word_difficulty_on_stimulus(self, demo):
        """The aggregated frame tints the true-scale stimulus."""
        agg_words = word_box_aggregate(demo.words, demo.text_col, demo.text_id, _TFD)
        assert not agg_words.empty
        fig = plots.make_scanpath_figure(
            agg_words,
            pd.DataFrame(),
            canvas_width=900,
            canvas_height=600,
            base_font_size=12,
            font_family="Arial",
            x_field="x",
            y_field="y",
            show_word_boxes=True,
            show_text=True,
            show_fixations=False,
            show_fixation_index=False,
            show_saccades=False,
            show_heatmap=True,
            color_by="value",
            heatmap_metric=None,
            marker_size_range=DEFAULT_MARKER_SIZE_RANGE,
            fixation_index_font_size=10,
            fixation_index_font_color="#111111",
            show_fixation_colorbar=True,
            show_heatmap_colorbar=True,
            fixation_color_range=None,
            heatmap_color_range=None,
            heatmap_style="Word boxes",
            heatmap_column="value",
            heatmap_title=_TFD.axis_label,
        )
        names = [t.name for t in fig.data]
        assert "words" in names  # the reading text, drawn as labels
        assert "heatmap colorbar" in names
        assert not any("fixation" in str(n).lower() for n in names)
        # One box shape per word, plus one tint per word that was actually read
        # — a zero-dwell word keeps its outline but stays uncoloured.
        shape_names = [s.name for s in fig.layout.shapes]
        assert sum("word_boxes" in str(n) for n in shape_names) == len(agg_words)
        read = int((pd.to_numeric(agg_words["value"], errors="coerce") > 0).sum())
        assert 0 < read < len(agg_words), "the demo text has some unread words"
        assert sum("heatmap" in str(n) for n in shape_names) == read
        colorbar = next(t for t in fig.data if t.name == "heatmap colorbar")
        assert colorbar.marker.colorbar.title.text == _TFD.axis_label


class TestPerReaderFigures:
    @pytest.mark.parametrize("kind,expected", [("violin", "violin"), ("box", "box")])
    def test_distribution_figure(self, demo, kind, expected):
        groups = reader_vs_cohort_values(demo.fixations, demo.participant, _FIX_DUR)
        assert set(groups) == {"This participant", "Cohort"}
        fig = corpus_figures.make_distribution_figure(
            groups, metric_label=_FIX_DUR.axis_label, kind=kind, **_FW
        )
        assert [t.type for t in fig.data] == [expected, expected]
        assert [t.name for t in fig.data] == ["This participant", "Cohort"]
        assert len(fig.data[0].y) == groups["This participant"].size
        assert fig.layout.yaxis.title.text == _FIX_DUR.axis_label
        assert fig.layout.showlegend is False

    def test_density_scatter(self, demo):
        df = saccade_vs_duration(demo.fixations, participant_id=demo.participant)
        fig = corpus_figures.make_density_scatter_figure(
            df,
            x_col="duration_ms",
            y_col="saccade_amplitude",
            x_label=_FIX_DUR.axis_label,
            y_label=_SACC.axis_label,
            **_FW,
        )
        assert [t.type for t in fig.data] == ["histogram2d"]
        assert len(fig.data[0].x) == len(df)
        assert f"n = {len(df)}" in fig.layout.title.text
        assert fig.layout.xaxis.title.text == _FIX_DUR.axis_label
        assert fig.layout.yaxis.title.text == _SACC.axis_label

    def test_progression_figure(self, demo):
        df = progressive_regressive_counts(
            demo.fixations, participant_id=demo.participant
        )
        assert not df.empty
        fig = corpus_figures.make_progression_figure(df, **_FW)
        assert [t.type for t in fig.data] == ["bar", "bar", "scatter"]
        assert [t.name for t in fig.data] == [
            "Progressive",
            "Regressive",
            "Regression share",
        ]
        assert len(fig.data[0].x) == len(df)
        assert fig.layout.barmode == "stack"  # counts stack to the trial total
        # The share rides a secondary axis pinned to 0–100 %.
        assert tuple(fig.layout.yaxis2.range) == (0, 1)
        assert fig.layout.yaxis2.tickformat == ".0%"

    def test_landing_curve(self, demo):
        # `demo` skips `harmonize_frames`, so its fixation ids are still the raw
        # 1-based ones and point at the *next* word. Correct them the way every
        # real load does.
        fixations = correct_word_id_offset(demo.words, demo.fixations)
        vals = landing_positions(demo.words, fixations, participant_id=demo.participant)
        # Unclipped: the fractions are over the experiment's box, so
        # nearly all sit inside [0, 1] on their own, and none is folded onto 1.0.
        assert vals.size and ((vals >= 0) & (vals <= 1)).mean() > 0.99
        assert (vals == 1.0).mean() < 0.01
        fig = corpus_figures.make_landing_curve_figure(vals, **_FW)
        assert [t.type for t in fig.data] == ["histogram"]
        assert len(fig.data[0].x) == vals.size
        assert f"n = {vals.size}" in fig.layout.title.text
        assert "0 = start" in fig.layout.xaxis.title.text
        assert fig.layout.yaxis.title.text == "Count"

    def test_landing_curve_in_pixels(self, demo):
        px = landing_positions(
            demo.words,
            demo.fixations,
            participant_id=demo.participant,
            as_fraction=False,
        )
        # The px path is unclipped, so it carries real distances into the word
        # box rather than the 0–1 fractions of the default path.
        assert px.max() > 1.0
        fig = corpus_figures.make_landing_curve_figure(px, as_fraction=False, **_FW)
        assert len(fig.data[0].x) == px.size
        np.testing.assert_allclose(fig.data[0].x, px)
        assert "px" in fig.layout.xaxis.title.text


class TestGroupComparisonFigures:
    def test_paired_bars_one_subplot_per_measure(self, demo):
        df = paired_group_summary(
            demo.fixations,
            [_FIX_DUR, _SACC],
            {"difficulty_level": ["Adv"]},
            {"difficulty_level": ["Ele"]},
            words=demo.words,
            fixations=demo.fixations,
        )
        assert len(df) == 4  # 2 measures × 2 groups
        fig = corpus_figures.make_paired_bars_figure(df, **_FW)
        assert all(t.type == "bar" for t in fig.data)
        assert len(fig.data) == 4
        assert [a.text for a in fig.layout.annotations] == [
            _FIX_DUR.label,
            _SACC.label,
        ]
        assert all(t.error_y.array is None for t in fig.data)
        assert fig.layout.title.text == "Group means per measure"
        medians = corpus_figures.make_paired_bars_figure(df, aggregate="median", **_FW)
        assert medians.layout.title.text == "Group medians per measure"
        # Each group is legended once, on the first subplot only.
        assert sum(bool(t.showlegend) for t in fig.data) == 2

    def test_difference_profile(self, demo):
        diff = group_word_difference(
            demo.words,
            demo.text_col,
            demo.text_id,
            _TFD,
            spec_a={"participant_id": [demo.readers[0]]},
            spec_b={"participant_id": [demo.readers[1]]},
        )
        assert not diff.empty
        fig = corpus_figures.make_difference_profile_figure(
            diff,
            measure_label=_TFD.axis_label,
            label_a="Reader A",
            label_b="Reader B",
            **_FW,
        )
        assert [t.type for t in fig.data] == ["bar"]
        bar = fig.data[0]
        assert len(bar.x) == len(diff)
        # Diverging scale centred on zero so +/- differences read symmetrically.
        assert bar.marker.cmin == -bar.marker.cmax
        assert bar.marker.cmax == pytest.approx(
            float(np.nanmax(np.abs(diff["diff"].to_numpy())))
        )
        assert bar.marker.colorbar.title.text == "Reader A − Reader B"
        assert fig.layout.yaxis.title.text == f"Δ {_TFD.axis_label}"
        # A zero line separates "slower" from "faster".
        assert len(fig.layout.shapes) == 1

    def test_stacked_two_group_heatmap(self, demo):
        long = two_group_word_profiles(
            demo.words,
            demo.text_col,
            demo.text_id,
            _TFD,
            spec_a={"participant_id": [demo.readers[0]]},
            spec_b={"participant_id": [demo.readers[1]]},
            label_a="Group A",
            label_b="Group B",
        )
        fig = corpus_figures.make_word_matrix_heatmap(
            long,
            row_col="group",
            measure_label=_TFD.axis_label,
            row_order=["Group A", "Group B"],
            **_FW,
        )
        assert [t.type for t in fig.data] == ["heatmap"]
        assert list(fig.data[0].y) == ["Group A", "Group B"]
        assert np.asarray(fig.data[0].z).shape[0] == 2


class TestNoDataFallbacks:
    """Every builder degrades to a titled "(no data)" placeholder, never raises."""

    def test_empty_inputs(self):
        empty = pd.DataFrame()
        figs = [
            corpus_figures.make_trend_figure(
                empty, x_col="trial_index", y_label="y", title="Trend", **_FW
            ),
            corpus_figures.make_small_multiples_figure(empty, measure_label="m", **_FW),
            corpus_figures.make_word_matrix_heatmap(
                empty, row_col="participant_id", measure_label="m", **_FW
            ),
            corpus_figures.make_word_profile_figure({}, measure_label="m", **_FW),
            corpus_figures.make_feature_scatter_figure(
                empty,
                measure_label="m",
                feature_label="f",
                categorical=False,
                **_FW,
            ),
            corpus_figures.make_word_rate_figure(empty, **_FW),
            corpus_figures.make_distribution_figure({}, metric_label="m", **_FW),
            corpus_figures.make_density_scatter_figure(
                empty, x_col="a", y_col="b", x_label="a", y_label="b", **_FW
            ),
            corpus_figures.make_progression_figure(empty, **_FW),
            corpus_figures.make_paired_bars_figure(empty, **_FW),
            corpus_figures.make_landing_curve_figure(np.array([]), **_FW),
            corpus_figures.make_difference_profile_figure(
                empty, measure_label="m", **_FW
            ),
        ]
        for fig in figs:
            assert len(fig.data) == 0
            assert "no data" in (fig.layout.title.text or "").lower()

    def test_all_nan_landing_values(self):
        fig = corpus_figures.make_landing_curve_figure(
            np.array([np.nan, np.nan]), **_FW
        )
        assert "no data" in (fig.layout.title.text or "").lower()


def test_the_trend_chart_still_imports_from_plots():
    """Scripts copied from the gallery import it from there."""
    from scanpath_studio.figures import corpus_figures, plots

    assert plots.make_trend_figure is corpus_figures.make_trend_figure
