"""Executable specification for multipart logical trials."""

from __future__ import annotations

import io
import json
import zipfile

import pandas as pd
import pytest

from scanpath_studio import api
from scanpath_studio.analysis.measures import (
    compute_per_word_measures,
    enrich_fixations,
)
from scanpath_studio.analysis.preprocessing import sentence_measures
from scanpath_studio.dataio.annotations import deserialize, serialize
from scanpath_studio.dataio.data import frame_fingerprint
from scanpath_studio.dataio.data_fields import TableKind
from scanpath_studio.dataio.dataset_overview import part_catalog_for_display
from scanpath_studio.dataio.multipart import (
    SCREEN_ID,
    SCREEN_INDEX,
    apply_trial_screens_manifest,
    extract_part,
    part_catalog,
)
from scanpath_studio.dataio.synthetic import (
    MULTIPART_EXPECTED,
    make_multipart_synthetic_data,
)
from scanpath_studio.figures.export import (
    ExportOptions,
    ExportRequest,
    bulk_export,
    screen_choices,
)
from scanpath_studio.ui.data_page import (
    _c_derived_tables,
)
from scanpath_studio.ui.tabs import (
    _build_compare_meta,
)
from tests.conftest import editor_key, plan_export


def _multipart_navigator_app():
    import streamlit as st

    from scanpath_studio.dataio.multipart import part_catalog
    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
    from scanpath_studio.ui.tabs import _render_screen_navigator

    words, fixations = make_multipart_synthetic_data()
    selected = _render_screen_navigator(part_catalog(words, fixations))
    st.write(f"Selected screen: {selected}")


def test_catalog_and_part_selection_preserve_order_geometry_and_clocks():
    words, fixations = make_multipart_synthetic_data()
    catalog = part_catalog(words, fixations)
    assert catalog[SCREEN_ID].tolist() == MULTIPART_EXPECTED["screens"]
    assert catalog["screen_index"].tolist() == MULTIPART_EXPECTED["screen_indexes"]
    assert (
        list(zip(catalog["canvas_width"], catalog["canvas_height"]))
        == (MULTIPART_EXPECTED["canvas_sizes"])
    )
    assert [
        len(extract_part(fixations, "synthetic", "multipart_demo", screen))
        for screen in MULTIPART_EXPECTED["screens"]
    ] == MULTIPART_EXPECTED["fixations_per_screen"]
    assert (
        int(fixations["timestamp_ms"].min()),
        int(fixations["timestamp_ms"].max()),
    ) == MULTIPART_EXPECTED["parent_timestamp_span"]
    assert fixations.groupby(SCREEN_ID)["screen_fixation_id"].min().eq(1).all()


def test_multipleye_display_prefers_fixation_order_over_stale_word_order():
    words, fixations = make_multipart_synthetic_data()
    words = words.copy()
    fixations = fixations.assign(screen_kind="reading")
    words["screen_index"] = words["screen_index"].map({1: 2, 2: 1})

    catalog = part_catalog_for_display(words, fixations)

    assert catalog[SCREEN_ID].tolist() == MULTIPART_EXPECTED["screens"]
    assert catalog["screen_index"].tolist() == MULTIPART_EXPECTED["screen_indexes"]


def test_scientific_enrichment_and_measures_never_cross_screen_boundary():
    words, fixations = make_multipart_synthetic_data()
    enriched = enrich_fixations(fixations)
    # The first fixation of screen 2 has no incoming cross-screen saccade.
    first_second = enriched[enriched[SCREEN_ID] == "question"].iloc[0]
    assert pd.isna(first_second["saccade_amplitude"])
    assert not bool(first_second["is_regression"])

    measured = compute_per_word_measures(fixations, words)
    word_zero = measured[measured["word_id"] == 0].set_index(SCREEN_ID)
    assert word_zero.loc["intro", "total_fixation_duration_ms"] == 100
    assert word_zero.loc["question", "total_fixation_duration_ms"] == 120


@pytest.mark.parametrize(
    ("renames", "names"),
    [
        ({}, "canonical"),
        # The dataset's own names: the screen columns come back under them.
        ({SCREEN_ID: "page", SCREEN_INDEX: "page_index"}, "source"),
    ],
)
def test_word_metrics_merge_back_onto_each_screens_words(renames, names):
    raw_words, raw_fixations = make_multipart_synthetic_data()
    words, fixations = api.load_scanpath_data(
        raw_words.rename(columns=renames),
        raw_fixations.rename(columns=renames),
        names=names,
    )
    screen = renames.get(SCREEN_ID, SCREEN_ID)
    number = renames.get(SCREEN_INDEX, SCREEN_INDEX)
    # Each screen numbers its words from 0, so without the screen a word id
    # names two rows of the trial.
    assert words.duplicated(["participant_id", "trial_id", "word_id"]).any()

    metrics = api.compute_word_metrics(words, fixations)

    assert {screen, number} <= set(metrics.columns)
    merged = words.merge(
        metrics,
        on=["participant_id", "trial_id", screen, "word_id"],
        how="outer",
        validate="one_to_one",
        suffixes=("", "_metrics"),
        indicator=True,
    )
    assert len(merged) == len(words)
    assert merged["_merge"].eq("both").all()
    assert merged[number].equals(merged[f"{number}_metrics"])
    totals = merged.set_index([screen, "word_id"])["total_fixation_duration_ms"]
    assert totals[("intro", 0)] == 100
    assert totals[("question", 0)] == 120


def test_data_page_tables_count_each_screens_words():
    """The derived tables are built from the word metrics, so they see
    every screen's words exactly as they see the words table's."""
    words, fixations = api.load_scanpath_data(
        *make_multipart_synthetic_data(), names="canonical"
    )
    built = _c_derived_tables(
        words,
        fixations,
        pd.DataFrame(),
        frame_fingerprint(words),
        frame_fingerprint(fixations),
        None,
        None,
    )

    trials = built["Trial summary"].set_index(SCREEN_ID)
    assert trials["n_words"].to_dict() == {"intro": 3, "question": 2}
    assert trials["skip_rate"].notna().all()
    # Five words read in 600 ms, not the three ids the two screens share.
    assert built["Participant summary"]["wpm"].tolist() == [500.0]
    assert len(built["Sentences"]) == len(sentence_measures(words, fixations)) == 2


def test_single_screen_word_metrics_carry_no_screen_columns(
    synthetic_words_df, synthetic_fixations_df
):
    metrics = api.compute_word_metrics(synthetic_words_df, synthetic_fixations_df)
    assert not {SCREEN_ID, SCREEN_INDEX} & set(metrics.columns)
    assert len(metrics) == len(synthetic_words_df)


def test_explicit_columns_auto_normalize_and_headless_api_selects_one_screen():
    words, fixations = make_multipart_synthetic_data()
    normalized_words, normalized_fixations = api.load_scanpath_data(
        words, fixations, names="canonical"
    )
    assert SCREEN_ID in normalized_words
    assert SCREEN_ID in normalized_fixations
    assert api.list_trials(normalized_words, normalized_fixations).shape == (1, 2)
    assert api.list_screens(normalized_words, normalized_fixations)[
        SCREEN_ID
    ].tolist() == [
        "intro",
        "question",
    ]

    first = api.plot_scanpath(
        normalized_words,
        normalized_fixations,
        "synthetic",
        "multipart_demo",
        # The canvas alone: a colour bar would widen the figure by its margin.
        show_fixation_colorbar=False,
        show_heatmap_colorbar=False,
    )
    second = api.plot_scanpath(
        normalized_words,
        normalized_fixations,
        "synthetic",
        "multipart_demo",
        screen="question",
        show_fixation_colorbar=False,
        show_heatmap_colorbar=False,
    )
    assert first.layout.width == 640
    assert second.layout.width == 800


def test_nested_manifest_maps_arbitrary_source_selectors():
    raw = pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t1"],
            "page_code": ["A", "B"],
        }
    )
    normalized = raw[["participant_id", "trial_id"]].copy()
    manifest = {
        "trials": [
            {
                "participant_id": "p1",
                "trial_id": "t1",
                "parts": [
                    {
                        "screen_id": "intro",
                        "screen_index": 1,
                        "canvas_width": 640,
                        "canvas_height": 480,
                        "words": {"page_code": "A"},
                    },
                    {
                        "screen_id": "question",
                        "screen_index": 2,
                        "canvas_width": 800,
                        "canvas_height": 600,
                        "words": {"page_code": "B"},
                    },
                ],
            }
        ]
    }
    attached = apply_trial_screens_manifest(normalized, raw, manifest, kind="words")
    assert attached[SCREEN_ID].tolist() == ["intro", "question"]
    assert attached["screen_index"].tolist() == [1, 2]


def test_a_screen_with_no_words_loads_and_draws_its_fixations_alone():
    """A screen nobody made word boxes for stays in the trial: it is listed,
    and plots and replays its fixations over no words."""
    from scanpath_studio.dataio.multipart import ScreensWithoutWordsWarning

    words, fixations = make_multipart_synthetic_data()
    words = words[words[SCREEN_ID] != "question"]
    with pytest.warns(ScreensWithoutWordsWarning, match="multipart_demo/question"):
        words, fixations = api.load_scanpath_data(words, fixations, names="canonical")

    parts = api.list_screens(words, fixations)
    assert parts[SCREEN_ID].tolist() == ["intro", "question"]
    figure = api.plot_scanpath(
        words, fixations, "synthetic", "multipart_demo", screen="question"
    )
    names = [trace.name for trace in figure.data]
    assert "Fixations" in names and "words" not in names
    assert api.animate_scanpath(
        words, fixations, "synthetic", "multipart_demo", screen="question"
    ).data


def test_a_screen_with_no_fixations_loads_and_draws_its_word_boxes_alone():
    """A screen the recording missed stays in the trial: it is listed, and it
    plots its word boxes over an empty fixation layer."""
    from scanpath_studio.dataio.multipart import ScreensWithoutFixationsWarning

    words, fixations = make_multipart_synthetic_data()
    fixations = fixations[fixations[SCREEN_ID] != "question"]
    with pytest.warns(ScreensWithoutFixationsWarning, match="multipart_demo/question"):
        words, fixations = api.load_scanpath_data(words, fixations, names="canonical")

    parts = api.list_screens(words, fixations)
    assert parts[SCREEN_ID].tolist() == ["intro", "question"]
    figure = api.plot_scanpath(
        words, fixations, "synthetic", "multipart_demo", screen="question"
    )
    assert figure.layout.width == 800  # the question screen's own canvas
    # The words, and no fixation or saccade layer.
    assert [trace.name for trace in figure.data] == ["words"]
    assert len(figure.data[0].x) == 2
    # A replay of it names the screen, not the trial, whose intro has fixations.
    with pytest.raises(ValueError, match="Screen 'question' of trial 'multipart_demo'"):
        api.animate_scanpath(
            words, fixations, "synthetic", "multipart_demo", screen="question"
        )


def test_parent_render_records_user_selected_transition_timing():
    words, fixations = make_multipart_synthetic_data()
    figures = api.render_trial_screens(
        words,
        fixations,
        "synthetic",
        "multipart_demo",
        animate=True,
        transition_mode="recorded",
    )
    assert list(figures) == ["intro", "question"]
    assert figures["intro"].layout.meta["transition_after_ms"] == 620
    assert figures["question"].layout.meta["transition_after_ms"] == 0


def test_screen_scoped_annotations_round_trip_without_changing_parent_keys():
    store = {
        ("p1", "t1"): {"star": True, "tags": [], "note": "parent"},
        ("p1", "t1", "intro"): {
            "star": False,
            "tags": ["Check alignment"],
            "note": "screen",
        },
    }
    assert deserialize(serialize(store)) == store


def test_bulk_export_writes_deterministic_per_screen_folders():
    words, fixations = make_multipart_synthetic_data()
    combos = api.list_trials(words, fixations)
    payload, progress = bulk_export(
        ExportRequest(
            combos,
            words,
            fixations,
            canvas_width=1200,
            canvas_height=800,
            base_font_size=16,
            font_family="Arial",
            x_field="x",
            y_field="y",
            settings={},
        ),
        ExportOptions(
            include_png=False,
            include_svg=False,
            include_plot_config=False,
            include_fixations=True,
        ),
    )
    assert progress.total_trials == 2
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        paths = archive.namelist()
    assert any("screens/screen-001-intro/fixations.csv" in path for path in paths)
    assert any("screens/screen-002-question/fixations.csv" in path for path in paths)


def test_bulk_export_keeps_only_the_chosen_screens():
    words, fixations = make_multipart_synthetic_data()
    combos = api.list_trials(words, fixations)
    assert screen_choices(words, fixations) == ["intro", "question"]
    options = ExportOptions(
        include_png=False,
        include_svg=False,
        include_plot_config=False,
        include_fixations=True,
        screens=("question",),
    )
    plan = plan_export(combos, words, fixations, options)
    assert (plan.trials, plan.units) == (1, 1)
    payload, progress = bulk_export(
        ExportRequest(
            combos,
            words,
            fixations,
            canvas_width=1200,
            canvas_height=800,
            base_font_size=16,
            font_family="Arial",
            x_field="x",
            y_field="y",
            settings={},
        ),
        options,
    )
    assert progress.total_trials == 1
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        paths = archive.namelist()
        readme = archive.read("README.md").decode()
    assert any("screens/screen-002-question/" in path for path in paths)
    assert not any("intro" in path for path in paths)
    assert "Screens: only question" in readme
    # A screen no trial shows leaves nothing to export.
    none = plan_export(combos, words, fixations, ExportOptions(screens=("missing",)))
    assert (none.trials, none.units) == (0, 0)


def test_parent_render_draws_only_the_chosen_screens():
    words, fixations = make_multipart_synthetic_data()
    figures = api.render_trial_screens(
        words, fixations, "synthetic", "multipart_demo", screens=["question"]
    )
    assert list(figures) == ["question"]
    assert figures["question"].layout.meta["screen_index"] == 2
    # One id as a string; a recorded transition never points past the last
    # screen drawn.
    only_intro = api.render_trial_screens(
        words,
        fixations,
        "synthetic",
        "multipart_demo",
        animate=True,
        transition_mode="recorded",
        screens="intro",
    )
    assert list(only_intro) == ["intro"]
    assert only_intro["intro"].layout.meta["transition_after_ms"] == 0
    with pytest.raises(ValueError, match="no screen 'nope'"):
        api.render_trial_screens(
            words, fixations, "synthetic", "multipart_demo", screens=["nope"]
        )


@pytest.mark.parametrize("with_figure", [True, False])
def test_each_screens_plot_config_records_its_own_canvas(with_figure):
    """The config beside a screen's figure records that screen's canvas, not the
    dataset's — with or without the figure."""
    words, fixations = make_multipart_synthetic_data()
    payload, _ = bulk_export(
        ExportRequest(
            api.list_trials(words, fixations),
            words,
            fixations,
            canvas_width=2560,
            canvas_height=1440,
            base_font_size=16,
            font_family="Arial",
            x_field="x",
            y_field="y",
            settings={},
        ),
        ExportOptions(
            include_png=False,
            include_svg=False,
            include_html=with_figure,
            include_plot_config=True,
        ),
    )
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        canvases = {
            name.split("/screens/")[1].split("/")[0]: json.loads(archive.read(name))[
                "canvas_px"
            ]
            for name in archive.namelist()
            if name.endswith("plot_config.json") and "/screens/" in name
        }
    assert canvases == {
        "screen-001-intro": {"width": 640, "height": 480},
        "screen-002-question": {"width": 800, "height": 600},
    }


def test_direct_comparison_selects_the_matching_screen_only():
    words, fixations = make_multipart_synthetic_data()
    other_words = words.assign(participant_id="other", trial_id="other_trial")
    other_fixations = fixations.assign(participant_id="other", trial_id="other_trial")
    meta = _build_compare_meta(
        pd.concat([words, other_words]),
        pd.concat([fixations, other_fixations]),
        "synthetic",
        "multipart_demo",
        "other",
        compare_trial="other_trial",
        compare_screen="question",
    )
    assert meta is not None
    assert meta["words"][SCREEN_ID].unique().tolist() == ["question"]
    assert meta["fixations"][SCREEN_ID].unique().tolist() == ["question"]


def test_comparison_lets_b_choose_its_own_screen_independent_of_a():
    """B's screen is its own choice, not A's forced onto it.

    A `compare_screen` is always B's own selection — `_build_compare_meta` has
    no notion of "A's screen" — so a value that would be meaningless as *A's* screen id (the fixture only
    has "intro"/"question") still works correctly as long as it identifies a
    real screen of B's own trial.
    """
    words, fixations = make_multipart_synthetic_data()
    other_words = words.assign(participant_id="other", trial_id="other_trial")
    other_fixations = fixations.assign(participant_id="other", trial_id="other_trial")
    meta = _build_compare_meta(
        pd.concat([words, other_words]),
        pd.concat([fixations, other_fixations]),
        "synthetic",
        "multipart_demo",
        "other",
        compare_trial="other_trial",
        compare_screen="intro",
    )
    assert meta is not None
    assert meta["words"][SCREEN_ID].unique().tolist() == ["intro"]
    assert meta["fixations"][SCREEN_ID].unique().tolist() == ["intro"]


def test_cross_dataset_comparison_scopes_b_to_its_own_chosen_screen():
    """A cross-dataset multipart B must not come back as *every* screen
    concatenated (as it would if `compare_screen` were dropped whenever
    `source is not None`) — each screen its own coordinate space, silently
    mixed into one frame. B choosing its own screen applies regardless of
    `source`, so a cross-dataset B is scoped exactly like a same-dataset one."""
    from scanpath_studio.dataio.experimental_setup import SetupSnapshot
    from scanpath_studio.ui.data_source import SecondaryDataset

    words, fixations = make_multipart_synthetic_data()
    source = SecondaryDataset(
        name="OtherCorpus",
        words=words,
        fixations=fixations,
        combos=pd.DataFrame(),
        setup=SetupSnapshot(),
    )
    meta = _build_compare_meta(
        pd.DataFrame(),  # unused: `source is not None` reads from `source` instead
        pd.DataFrame(),
        "synthetic",
        "multipart_demo",
        "synthetic",
        compare_trial="multipart_demo",
        compare_screen="question",
        source=source,
    )
    assert meta is not None
    assert meta["words"][SCREEN_ID].unique().tolist() == ["question"]
    assert meta["fixations"][SCREEN_ID].unique().tolist() == ["question"]


def test_in_app_screen_navigator_keeps_parent_and_steps_in_recorded_order():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_multipart_navigator_app).run()
    assert not at.exception, at.exception
    assert at.selectbox(key=editor_key(at, "single_screen_id")).value == "intro"
    assert at.button(key="single_screen_previous").disabled
    assert not at.button(key="single_screen_next").disabled

    at.button(key="single_screen_next").click().run()
    assert at.selectbox(key=editor_key(at, "single_screen_id")).value == "question"
    assert at.button(key="single_screen_next").disabled


def _two_screen_navigators_app():
    """Stand-ins for A's own navigator and B's (`key_prefix="single_compare"`)
    — the two real surfaces in Compare mode, each over its own multipart
    trial."""
    from scanpath_studio.dataio.multipart import part_catalog
    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
    from scanpath_studio.ui.tabs import _render_screen_navigator

    words, fixations = make_multipart_synthetic_data()
    catalog = part_catalog(words, fixations)
    _render_screen_navigator(catalog)
    _render_screen_navigator(catalog, key_prefix="single_compare")


def test_as_and_bs_screen_navigators_stay_independent():
    """Distinct keys, so stepping one never touches the other — the
    same guarantee the trial pickers already have for A vs B."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_two_screen_navigators_app).run()
    assert not at.exception, at.exception
    assert at.selectbox(key=editor_key(at, "single_screen_id")).value == "intro"
    assert at.selectbox(key=editor_key(at, "single_compare_screen_id")).value == "intro"

    at.button(key="single_compare_screen_next").click().run()
    assert not at.exception, at.exception
    assert (
        at.selectbox(key=editor_key(at, "single_compare_screen_id")).value == "question"
    )
    # A's own navigator is untouched by stepping B's.
    assert at.selectbox(key=editor_key(at, "single_screen_id")).value == "intro"


def _single_screen_navigator_app():
    from scanpath_studio.dataio.multipart import part_catalog
    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
    from scanpath_studio.ui.tabs import _render_screen_navigator

    words, fixations = make_multipart_synthetic_data()
    # One row = one screen: the case the slider must NOT render for.
    _render_screen_navigator(part_catalog(words, fixations).head(1))


def test_the_screen_navigator_steps_with_no_slider():
    """The screen navigator is a compact cell at the end of the trial row: a
    dropdown + ◀ ▶, with no scrubbing slider — a trial has few screens. ◀ ▶ move
    ``single_screen_id``, and each end disables its step."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_multipart_navigator_app).run()
    assert not at.exception, at.exception
    assert len(at.select_slider) == 0
    assert at.selectbox(key=editor_key(at, "single_screen_id")).value == "intro"
    assert at.button(key="single_screen_previous").disabled

    at.button(key="single_screen_next").click().run()
    assert at.selectbox(key=editor_key(at, "single_screen_id")).value == "question"
    assert not at.button(key="single_screen_previous").disabled


def test_single_screen_trial_renders_no_slider():
    """A one-option ``st.select_slider`` throws ``RangeError`` in the browser and
    blanks the tab. AppTest runs no frontend, so it cannot catch that directly —
    what it *can* pin is the guard: at one screen, no slider is built at all."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_single_screen_navigator_app).run()
    assert not at.exception, at.exception
    assert at.selectbox(key=editor_key(at, "single_screen_id")).value == "intro"
    assert len(at.select_slider) == 0


def test_screen_steps_live_in_a_railbtn_cluster():
    """The ◀ ▶ pair must sit in a ``railbtn_*`` container.

    That key is the whole mechanism behind the alignment: styles.py lays every
    ``[class*="st-key-railbtn_"]`` out as a right-packed flex row with a shared
    pill shape, so the screen row lands on the same edge as the trial picker's
    ◀ ▶ ⇅ and the Filter-by **More**. A's navigator and B's each keep their
    pair together in their own cluster.
    """
    from streamlit.testing.v1 import AppTest

    from scanpath_studio.ui.styles import get_app_css
    from tests.conftest import find_keyed

    at = AppTest.from_function(_two_screen_navigators_app).run()
    assert not at.exception, at.exception
    for prefix in ("single", "single_compare"):
        clusters = []
        for step in ("previous", "next"):
            _button, around = find_keyed(at, f"{prefix}_screen_{step}")
            # The steps are the cluster's own children, not a column's.
            clusters.append(around[-1])
        assert clusters[0] is clusters[1]
        assert clusters[0].key.startswith("railbtn_"), clusters[0].key
    # ...and the shared rule must actually match that key.
    assert '[class*="st-key-railbtn_"] {' in get_app_css()


def test_a_stamped_screen_order_survives_a_mapping_that_does_not_name_it():
    """`screen_index` is not part of the mapping: the corpora that need it stamp
    it onto their frames, and normalization, which rebuilds the frame from the
    mapping, must keep that stamp rather than re-derive order from row order.
    Otherwise MultiplEYE's per-reader question order disagrees between the
    tables and the 🗂️ Data page crashes. A schema without `screen_index` must
    keep it."""
    from scanpath_studio.dataio.data import normalize, propose_word_schema

    words, _ = make_multipart_synthetic_data()
    # Rows in the *reverse* of the recorded screen order: row order is what
    # the stamp has to beat.
    stamped = words.assign(
        screen_index=words[SCREEN_ID].map({"intro": 1, "question": 2})
    ).iloc[::-1]
    schema = propose_word_schema(stamped)
    schema.pop("screen_index", None)
    out = normalize(TableKind.WORDS, stamped, schema).frame
    order = out.drop_duplicates(SCREEN_ID).set_index(SCREEN_ID)["screen_index"]
    assert order.to_dict() == {"intro": 1, "question": 2}


def _paged_pair(word_pages, fixation_pages, *, word_index=None, fix_index=None):
    """A stimulus-level Words table (one box per page, pages listed in
    ``word_pages`` order) and one reading that fixates ``fixation_pages`` in
    that order. ``*_index`` maps a page to the screen number its table maps."""
    words = pd.DataFrame(
        {
            "text_id": "story",
            "page": word_pages,
            "word_id": 0,
            "word": [f"w_{page}" for page in word_pages],
            "x": 0.0,
            "y": 0.0,
            "width": 50.0,
            "height": 20.0,
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": "p1",
            "trial_id": "story",
            "text_id": "story",
            "page": fixation_pages,
            "x": 10.0,
            "y": 10.0,
            "duration_ms": 200,
            "onset": range(0, 300 * len(fixation_pages), 300),
        }
    )
    word_schema = {
        "trial": "text_id",
        "text_id": "text_id",
        "screen_id": "page",
        "word_id": "word_id",
        "text": "word",
        "x": "x",
        "y": "y",
        "width": "width",
        "height": "height",
    }
    fixation_schema = {
        "participant": "participant_id",
        "trial": "trial_id",
        "text_id": "text_id",
        "screen_id": "page",
        "x": "x",
        "y": "y",
        "duration": "duration_ms",
        "timestamp": "onset",
    }
    if word_index:
        words["page_no"] = words["page"].map(word_index)
        word_schema["screen_index"] = "page_no"
    if fix_index:
        fixations["page_no"] = fixations["page"].map(fix_index)
        fixation_schema["screen_index"] = "page_no"
    return api.load_scanpath_data(
        words,
        fixations,
        word_schema=word_schema,
        fixation_schema=fixation_schema,
        names="canonical",
    )


def test_an_unmapped_screen_order_follows_the_reading_not_the_word_file():
    """With no screen number mapped, each table numbers its screens in the order
    it first lists them, and a word file that lists ``page_10`` before
    ``page_2`` disagrees with the reading. The Words table takes the reading's
    order, and every screen plots."""
    words, fixations = _paged_pair(
        ["page_1", "page_10", "page_2"], ["page_1", "page_2", "page_10"]
    )
    parts = api.list_screens(words, fixations)
    assert parts[SCREEN_ID].tolist() == ["page_1", "page_2", "page_10"]
    order = words.drop_duplicates(SCREEN_ID).set_index(SCREEN_ID)["screen_index"]
    assert order.to_dict() == {"page_1": 1, "page_2": 2, "page_10": 3}
    for screen in parts[SCREEN_ID]:
        api.plot_scanpath(words, fixations, "p1", "story", screen=screen)


def test_a_mapped_screen_order_wins_over_a_derived_one():
    words, fixations = _paged_pair(
        ["page_1", "page_2", "page_3"],
        ["page_3", "page_1", "page_2"],
        word_index={"page_1": 1, "page_2": 2, "page_3": 3},
    )
    parts = api.list_screens(words, fixations)
    assert parts[SCREEN_ID].tolist() == ["page_1", "page_2", "page_3"]


def test_two_mapped_screen_orders_that_disagree_are_still_refused():
    words, fixations = _paged_pair(
        ["page_1", "page_2"],
        ["page_1", "page_2"],
        word_index={"page_1": 1, "page_2": 2},
        fix_index={"page_1": 2, "page_2": 1},
    )
    with pytest.raises(ValueError, match="conflicts across tables"):
        api.list_screens(words, fixations)


def test_an_unmapped_screen_index_column_does_not_make_a_table_multipart():
    """With no screen field mapped, a raw `screen_index` column must not ride
    through the stamp path above — deriving a `screen_id` from it would leave an
    Words table multipart after its screen fields were cleared, and the pair
    would be refused ("Multipart identity is present in only one report")."""
    from scanpath_studio.dataio.data import normalize
    from scanpath_studio.dataio.multipart import (
        has_screen_identity,
        validate_matching_parts,
    )

    words = pd.DataFrame(
        {
            "participant_id": ["p1", "p1"],
            "trial_id": ["t1", "t1"],
            "word_id": [0, 1],
            "text": ["a", "b"],
            "x": [0, 10],
            "y": [0, 0],
            "width": [10, 10],
            "height": [10, 10],
            "screen_index": [1, 1],
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p1"],
            "trial_id": ["t1"],
            "x": [5.0],
            "y": [5.0],
            "duration_ms": [100],
        }
    )
    word_schema = {
        "participant": "participant_id",
        "trial": "trial_id",
        "word_id": "word_id",
        "text": "text",
        "x": "x",
        "y": "y",
        "width": "width",
        "height": "height",
    }
    fixation_schema = {
        "participant": "participant_id",
        "trial": "trial_id",
        "x": "x",
        "y": "y",
        "duration": "duration_ms",
    }
    out_words = normalize(TableKind.WORDS, words, word_schema).frame
    assert not has_screen_identity(out_words)
    validate_matching_parts(
        out_words, normalize(TableKind.FIXATIONS, fixations, fixation_schema).frame
    )


def test_a_co_animation_draws_one_screen_of_a_multipart_second_reading():
    """`trial_b=` cuts B to one trial, and a multipart B must not draw all its
    screens as one trail in A's coordinates — each screen is its own coordinate
    space. B keeps its first recorded screen, as A
    does without `screen=` and as the app's B navigator starts; B frames cut to
    another screen with `extract_part` pick that one instead."""
    words, fixations = make_multipart_synthetic_data()
    pid, tid = "synthetic", "multipart_demo"

    def trace_b(fig):
        (trace,) = [trace for trace in fig.data if trace.name == "Scanpath B"]
        return trace

    first = api.animate_scanpath(words, fixations, pid, tid, trial_b=(pid, tid))
    assert len(trace_b(first).x) == MULTIPART_EXPECTED["fixations_per_screen"][0]
    # The two screens differ in size, so A's question screen cannot co-animate
    # with B's first page in one coordinate space.
    from scanpath_studio.dataio.experimental_setup import IncomparableScreensError

    with pytest.raises(IncomparableScreensError):
        api.animate_scanpath(
            words, fixations, pid, tid, screen="question", trial_b=(pid, tid)
        )
    picked = api.animate_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="question",
        trial_b=(pid, tid),
        screen_b="question",
    )
    assert len(trace_b(picked).x) == MULTIPART_EXPECTED["fixations_per_screen"][1]

    chosen = api.animate_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="question",
        words_b=extract_part(words, pid, tid, "question"),
        fixations_b=extract_part(fixations, pid, tid, "question"),
    )
    assert len(trace_b(chosen).x) == MULTIPART_EXPECTED["fixations_per_screen"][1]


def _per_sentence_app():
    import streamlit as st

    from scanpath_studio.dataio.synthetic import make_multipart_synthetic_data
    from scanpath_studio.ui import corpus_tab

    words, fixations = make_multipart_synthetic_data()
    if not st.checkbox("Show sentence summary", value=True):
        return
    # One text over both screens, so only the screen tells their sentence 1s apart.
    corpus_tab._render_per_sentence_tab(
        corpus_tab.CorpusContext(
            words.assign(text_id="same"),
            fixations.assign(text_id="same"),
            {},
            1280,
            720,
            16,
            "Arial",
        )
    )


def test_per_sentence_keeps_each_screens_sentences_apart():
    """Sentence ids restart per screen, so a sentence is keyed by its
    screen too — screen 1's sentence 1 is never averaged with screen 2's."""
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_per_sentence_app).run()
    assert not at.exception, at.exception
    at.selectbox(key=editor_key(at, "sentence_measure")).set_value("total_dur").run()
    summary = at.dataframe[0].value
    assert list(summary[SCREEN_ID]) == ["intro", "question"]
    assert list(summary["sentence_id"]) == [1, 1]
    assert summary["Mean total fixation duration (ms)"].nunique() == 2
    at.selectbox(key=editor_key(at, "sentence_measure")).set_value("n_words").run()
    at.selectbox(key=editor_key(at, "sentence_aggregate")).set_value("Median").run()
    at.checkbox[0].uncheck().run()
    at.checkbox[0].check().run()
    assert "Median sentence length (words)" in at.dataframe[0].value


def _export_options_app():
    import pandas as pd
    import streamlit as st

    from scanpath_studio.ui.export_ui import render_export_options

    combos = pd.DataFrame({"participant_id": ["p"], "trial_id": ["t"]})
    options = render_export_options(st, combos, screen_options=["intro", "question"])
    st.write(f"screens={options.screens}")


def test_export_panel_offers_a_screens_picker():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_export_options_app).run()
    picker = at.multiselect(key=editor_key(at, "export_screens"))
    assert picker.options == ["intro", "question"]
    assert any("screens=None" in md.value for md in at.markdown)
    picker.set_value(["question"]).run()
    assert any("screens=('question',)" in md.value for md in at.markdown)


def test_a_replay_of_each_screen_leaves_out_one_with_no_fixations():
    """Replaying every screen of a trial skips a screen the recording missed,
    with a warning naming it; asking for that screen by name is refused."""
    words, fixations = make_multipart_synthetic_data()
    fixations = fixations[fixations[SCREEN_ID] != "question"]
    with pytest.warns(UserWarning):
        words, fixations = api.load_scanpath_data(words, fixations, names="canonical")

    with pytest.warns(UserWarning, match="Screen 'question'.*left out"):
        figures = api._render_trial_screens(
            words,
            fixations,
            "synthetic",
            "multipart_demo",
            animate=True,
            transition_mode="instant",
            screens=None,
            options={},
        )
    assert list(figures) == ["intro"]
    with pytest.raises(ValueError, match="Screen 'question'"):
        api._render_trial_screens(
            words,
            fixations,
            "synthetic",
            "multipart_demo",
            animate=True,
            transition_mode="instant",
            screens=["question"],
            options={},
        )


def test_a_missed_middle_screen_keeps_its_place_in_the_trial():
    """With no screen order mapped, the fixations order the screens; a screen
    only the words list goes after the one the words list before it."""
    words = pd.DataFrame(
        {
            "participant_id": ["p"] * 3,
            "trial_id": ["t"] * 3,
            "page": ["p1", "p2", "p3"],
            "word_id": [0, 0, 0],
            "text": ["one", "two", "three"],
            "x": [0.0] * 3,
            "y": [0.0] * 3,
            "width": [40.0] * 3,
            "height": [20.0] * 3,
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p", "p"],
            "trial_id": ["t", "t"],
            "page": ["p1", "p3"],
            "x": [10.0, 10.0],
            "y": [5.0, 5.0],
            "duration_ms": [100, 120],
        }
    )
    with pytest.warns(UserWarning, match="p/t/p2"):
        words, fixations = api.load_scanpath_data(words, fixations, names="canonical")
    parts = api.list_screens(words, fixations)
    assert parts[SCREEN_ID].tolist() == ["p1", "p2", "p3"]


def test_rows_with_no_screen_id_keep_their_place_when_screens_interleave():
    """A blank Screen ID cell in either table neither breaks the screen order
    nor gets a number of its own."""
    words = pd.DataFrame(
        {
            "participant_id": ["p"] * 4,
            "trial_id": ["t"] * 4,
            "page": ["p1", None, "p2", "p3"],
            "word_id": [0, 1, 0, 0],
            "text": ["one", "x", "two", "three"],
            "x": [0.0] * 4,
            "y": [0.0] * 4,
            "width": [40.0] * 4,
            "height": [20.0] * 4,
        }
    )
    fixations = pd.DataFrame(
        {
            "participant_id": ["p"] * 3,
            "trial_id": ["t"] * 3,
            "page": ["p1", "p3", None],
            "x": [10.0] * 3,
            "y": [5.0] * 3,
            "duration_ms": [100, 120, 90],
        }
    )
    with pytest.warns(UserWarning):
        words, fixations = api.load_scanpath_data(words, fixations, names="canonical")
    parts = api.list_screens(words, fixations)
    assert parts[SCREEN_ID].tolist() == ["p1", "p2", "p3"]


def test_a_replay_of_a_trial_with_no_fixations_on_any_screen_is_refused():
    words, fixations = make_multipart_synthetic_data()
    other = words.assign(trial_id="words_only")
    words = pd.concat([words, other], ignore_index=True)
    with pytest.warns(UserWarning):
        words, fixations = api.load_scanpath_data(words, fixations, names="canonical")
    with pytest.raises(ValueError, match="no fixations to replay"):
        api.render_trial_screens(
            words, fixations, "synthetic", "words_only", animate=True
        )
