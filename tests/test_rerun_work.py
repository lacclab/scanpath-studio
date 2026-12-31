"""What a rerun costs, on every view and panel.

Streamlit reruns the whole script on every click. The data work — reading and
normalizing tables, assigning fixations to words, the trial pool, the corpus
summaries, the data checks — is cached so a rerun skips it; a step that
misses its cache makes every click slower on a large corpus. Each view and
panel is drawn, then rerun: a rerun that changes nothing does no work at all,
and one that changes a plot setting only redraws the figure.

Three signals are counted:
- every miss of a `st.cache_data` / `st.cache_resource` function, by name, and
  every `data.frame_cache` build, by slot;
- the expensive data functions themselves, wherever they are imported, for
  work done outside any cache;
- `progress.report`, which a slow step calls while it works.

What runs while a figure builder draws is that figure's drawing, but it must
stay the size of a trial: the tables a builder is handed and the data work it
does hold a few trials' rows, and its gaze samples two readings'. A builder
handed the whole corpus would make every redraw corpus-sized.
"""

from __future__ import annotations

import shutil
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import pytest
from streamlit.runtime.caching import cache_utils
from streamlit.testing.v1 import AppTest

import scanpath_studio.ui.app  # every importer exists before the patch
from scanpath_studio import api
from scanpath_studio.analysis import aggregation, measures
from scanpath_studio.dataio import (
    data,
    dataset_overview,
    item_annotations,
    persistence,
    sample_store,
    source_tables,
)
from scanpath_studio.dataio import metadata as md
from scanpath_studio.dataio.corpora import CORPORA
from scanpath_studio.dataio.item_annotations import Item
from scanpath_studio.figures import plots
from scanpath_studio.shared import progress
from scanpath_studio.shared.constants import (
    DATA_INSPECTION_KEY,
    DATA_LIBRARY,
    DATASET_EDITOR_OPEN_KEY,
    DEMO_CHOICE,
    DOWNLOAD_DIR_ENV,
    VIEW_CORPUS,
    VIEW_DATA,
    VIEW_SCANPATH,
)
from scanpath_studio.shared.session_keys import (
    COMPARE_EXTRA_COUNT,
    COMPARE_SOURCE_STATE_KEY,
    CORPUS_SUBTAB,
)
from scanpath_studio.ui import (
    comparisons_tab,
    corpus_tab,
    dataset_editor,
    dialogs,
    tabs,
)
from scanpath_studio.ui.corpus_datasets import _filter_key
from scanpath_studio.ui.trial_filters_ui import metadata_filter_key
from scanpath_studio.ui.url_state import SHARE_CODE, SNIPPET_APP
from tests import made_up_study
from tests.conftest import APP_SCRIPT, editor_key, pin_data_view, pin_view
from tests.package_modules import load

#: Each public corpus' check that its files are here.
PRESENCE_CHECKS = [(load(corpus.key), f"{corpus.key}_present") for corpus in CORPORA]
#: The data work a rerun must not redo outside a cache.
DATA_WORK = [
    (data, "normalize"),
    (data, "harmonize_frames"),
    # The auto-detected mappings, kept per table (`app._proposed_schema`): the
    # Words one reads cells, not only the header.
    (data, "propose_word_schema"),
    (data, "propose_fixation_schema"),
    # The Raw gaze one passes over an empty X/Y candidate column.
    (data, "propose_raw_gaze_schema"),
    (data, "filter_to_keys"),
    (data, "trial_keys"),
    (measures, "compute_per_word_measures"),
    (measures, "enrich_fixations"),
    (measures, "assign_fixations_to_words"),
    (aggregation, "corpus_overview"),
    (aggregation, "pooled_word_measure_vs_feature"),
    (aggregation, "text_screen_options"),
    (dataset_overview, "stimuli_table"),
    (dataset_overview, "text_screens"),
    # The summary tables, each a pass over the pool.
    (aggregation, "summary_inputs"),
    (aggregation, "trial_summary_table"),
    (aggregation, "reader_summary_table"),
    # Per participant's views, each a pass over the pool for one reader.
    (aggregation, "metric_over_time"),
    (aggregation, "saccade_vs_duration"),
    (aggregation, "progressive_regressive_counts"),
    (aggregation, "landing_positions"),
    # The annotated fixations' and words' rows of the dataset's tables.
    (item_annotations, "readings_of_words"),
    (item_annotations, "place_marks"),
    (item_annotations, "item_table"),
    # The Comparisons subtab's options and matches, each a pass over the pool.
    (comparisons_tab, "_generation_column_options"),
    (comparisons_tab, "_collect_generations"),
    # ✏️ Edit dataset's reads of a dataset's copy of its files, and its counts.
    (source_tables, "read_kept_table"),
    (dataset_editor, "census_rows"),
    # Whether each public corpus' files are here: the picker and the Dataset
    # library ask after every corpus, and on a network share each check is
    # many round trips.
    *PRESENCE_CHECKS,
]
#: The figure builders: a plot setting may redraw, nothing else may.
FIGURE_WORK = [
    (plots, "make_scanpath_figure"),
    (plots, "make_scanpath_animation"),
    (plots, "build_scanpath_replay"),
    (plots, "make_comparison_figure"),
]
#: The most rows a figure builder's tables, or the data work it does, may hold:
#: a few trials' worth, far below the bundled demo's whole corpus (3,046
#: fixations, 3,786 words).
TRIAL_ROWS = 1000
#: The most gaze samples a builder may be handed: Compare's two readings (the
#: demo's longest has about 31,700), far below the demo's 654,967.
TRIAL_SAMPLES = 65_000


_WORDS, _FIXATIONS = api.load_sample_data(names="canonical")
#: The package folder of this checkout, which holds the sample data.
_CHECKOUT_SAMPLE = sample_store.package_folder()
_STAR = {"star": True, "tags": [], "note": ""}


def _demo_reading(row: int = 0) -> tuple[str, str]:
    return tuple(map(str, api.list_trials(_WORDS, _FIXATIONS).iloc[row, :2]))


_ANNOTATED_SCREEN = (*_demo_reading(), "Paragraph")
#: A static figure whose reading has an annotated fixation and word.
_ANNOTATED = {
    "single_animate": False,
    "trial_annotations": {
        _ANNOTATED_SCREEN: {
            **_STAR,
            "fixations": [
                {"fixation_id": "3", "eye": "R", "flagged": True, "tags": []}
            ],
            "words": [{"word_id": "4", "flagged": False, "tags": ["Rare"]}],
        },
        # On no item of the demo, so it is looked up once and stays as it is.
        _demo_reading(): {
            **_STAR,
            "fixations": [{"fixation_id": "9999", "flagged": True, "tags": []}],
        },
    },
}


def _trial_halves():
    """A trial metadata table splitting the demo's trials in two by ``half``."""
    ids = sorted(_FIXATIONS["trial_id"].astype(str).unique())
    halves = ["x" if i % 2 else "y" for i in range(len(ids))]
    frame = pd.DataFrame({"trial_id": ids, "half": halves})
    return md.Grain.TRIAL.build(frame, "trial_id", source_name="trials.csv")


def _subtab(name: str) -> str:
    from scanpath_studio.ui.tabs import subtab_labels_for

    return next(
        label
        for label in subtab_labels_for(simple=False, line_assignment=False)
        if label.endswith(name)
    )


_READING = _demo_reading()

VIEWS = {
    "scanpath": (VIEW_SCANPATH, {}),
    **{
        f"scanpath · {name}": (VIEW_SCANPATH, {"single_subtab": _subtab(name)})
        for name in ("Stimulus & context", "Comparisons", "Export", "Share")
    },
    "scanpath · Export · Code for this bundle": (
        VIEW_SCANPATH,
        {"single_subtab": _subtab("Export"), "bulk_export_code": True},
    ),
    "scanpath · Share · Code · Open it in the app": (
        VIEW_SCANPATH,
        {
            "single_subtab": _subtab("Share"),
            "share_section": SHARE_CODE,
            "snippet_purpose": SNIPPET_APP,
        },
    ),
    "scanpath · filtered": (
        VIEW_SCANPATH,
        {"trial_annotations": {_READING: _STAR}},
        # Filters are seeded on the first run, so they are set after it.
        {"filter_participants": [_READING[0]], "filter_favorites": True},
    ),
    "scanpath · trial metadata filter": (
        VIEW_SCANPATH,
        {md.TRIAL_SESSION_KEY: _trial_halves()},
        {metadata_filter_key("half", grain="trial"): ["x"]},
    ),
    "scanpath · summary hidden": (VIEW_SCANPATH, {"single_show_chips": False}),
    "scanpath · fixations panel": (VIEW_SCANPATH, {"single_data_panel": "Fixations"}),
    "scanpath · AOIs panel": (VIEW_SCANPATH, {"single_data_panel": "AOIs"}),
    "scanpath · panel closed, last AOIs": (
        VIEW_SCANPATH,
        {"_data_panel_last_table": "AOIs"},
    ),
    "replay": (VIEW_SCANPATH, {"single_animate": True}),
    "replay · trail": (
        VIEW_SCANPATH,
        {"single_animate": True, "global_trail_fixations": True},
    ),
    "scanpath · axis range": (
        VIEW_SCANPATH,
        {"global_x_range": (100.0, 900.0), "global_y_range": (50.0, 600.0)},
    ),
    # Its menu open, so the rail works out the peak its range ends at.
    "scanpath · smoothed heatmap": (
        VIEW_SCANPATH,
        {
            "global_show_heatmap": True,
            "global_heatmap_style": "Smoothed",
            "plot_menu_heatmap": True,
            "plot_detail_heat_scale": True,
        },
    ),
    "compare": (VIEW_SCANPATH, {"single_compare_toggle": True}),
    "compare · raw gaze": (
        VIEW_SCANPATH,
        {"single_compare_toggle": True, "global_show_raw_gaze": True},
    ),
    # C and D's rows in the chip table count their own samples.
    "compare · C and D · raw gaze": (
        VIEW_SCANPATH,
        {
            "single_compare_toggle": True,
            COMPARE_EXTRA_COUNT: 2,
            "global_show_raw_gaze": True,
            "trial_chip_fields": ["@gaze_sample_count", "@reading_time_s"],
        },
    ),
    "compare · B filtered": (
        VIEW_SCANPATH,
        {
            "single_compare_toggle": True,
            "trial_annotations": {_READING: _STAR, _demo_reading(1): _STAR},
        },
        {"cmpfilter_favorites": True},
    ),
    # C's own filters narrow its pool as B's do (`tabs._extra_narrowed`).
    "compare · C filtered": (
        VIEW_SCANPATH,
        {
            "single_compare_toggle": True,
            COMPARE_EXTRA_COUNT: 1,
            "trial_annotations": {_READING: _STAR, _demo_reading(1): _STAR},
        },
        {"cmp2filter_favorites": True},
    ),
    # B's samples are narrowed with its pool (`tabs._narrow_secondary`).
    "compare · B filtered · raw gaze": (
        VIEW_SCANPATH,
        {
            "single_compare_toggle": True,
            "global_show_raw_gaze": True,
            "trial_annotations": {_READING: _STAR, _demo_reading(1): _STAR},
        },
        {"cmpfilter_participants": [_READING[0]], "cmpfilter_favorites": True},
    ),
    **{
        f"corpus · {name}": (VIEW_CORPUS, {CORPUS_SUBTAB: name})
        for name in (
            "Overview",
            "Text characteristics",
            "Per text",
            "Per participant",
            "Groups",
        )
    },
    "corpus · Text characteristics · one screen": (
        VIEW_CORPUS,
        {CORPUS_SUBTAB: "Text characteristics"},
        {"corpus_characteristic_screen": "Paragraph"},
    ),
    "corpus · Overview · all texts": (
        VIEW_CORPUS,
        {CORPUS_SUBTAB: "Overview"},
        {"corpus_show": "All"},
    ),
    "corpus · Per text · Measure vs feature · all texts": (
        VIEW_CORPUS,
        {CORPUS_SUBTAB: "Per text"},
        {"ptext_view": "Measure vs feature", "ptext5_words": "All texts"},
    ),
    "corpus · Overview · selected text": (
        VIEW_CORPUS,
        {CORPUS_SUBTAB: "Overview"},
        {"corpus_inspect_text": _WORDS["text_id"].iloc[0]},
    ),
    **{
        f"corpus · Per participant · {name}": (
            VIEW_CORPUS,
            {CORPUS_SUBTAB: "Per participant"},
            {"prdr_view": name},
        )
        # The first view is the default "corpus · Per participant" draws.
        for name in (view.name for view in corpus_tab._READER_VIEWS[1:])
    },
    **{
        f"corpus · Per text · {name}": (
            VIEW_CORPUS,
            {CORPUS_SUBTAB: "Per text"},
            {"ptext_view": name},
        )
        # The first view is the default "corpus · Per text" draws.
        for name in (view.name for view in corpus_tab._TEXT_VIEWS[1:])
    },
    **{
        f"corpus · Compare groups · {name}": (
            VIEW_CORPUS,
            {CORPUS_SUBTAB: "Groups"},
            {"cmp_view": name},
        )
        # The first view is the default "corpus · Groups" draws.
        for name in (view.name for view in corpus_tab._GROUPS_VIEWS[1:])
    },
    # Compare two groups off: the one-group views.
    **{
        f"corpus · One group · {name}": (
            VIEW_CORPUS,
            {CORPUS_SUBTAB: "Groups"},
            {"groups_compare": False, "pgrp_view": name},
        )
        for name in (view.name for view in corpus_tab._GROUP_VIEWS)
    },
    **{
        f"data · {name}": (VIEW_DATA, {DATA_INSPECTION_KEY: name})
        for name in ("Overview", "Tables", "Data checks", "Annotations")
    },
    # Annotated fixations and words, which the static figure outlines.
    **{
        f"scanpath · annotated, {name}": (VIEW_SCANPATH, {**_ANNOTATED, **state})
        for name, state in {
            "panel closed": {},
            "fixations panel": {"single_data_panel": "Fixations"},
            "word dialog": {
                dialogs.OPEN_DIALOG_KEY: dialogs.AnnotateItems(
                    "words", _ANNOTATED_SCREEN, (Item("4"),), "Word"
                )
            },
        }.items()
    },
    **{
        f"data · Annotations · {part}": (
            VIEW_DATA,
            {
                **_ANNOTATED,
                DATA_INSPECTION_KEY: "Annotations",
                "dataset_annotations_part": part,
            },
        )
        for part in ("fixations", "words")
    },
    # The made-up study: its own samples, its design's groups, and as B.
    "study · scanpath · raw gaze": (
        VIEW_SCANPATH,
        {"data_source_choice": made_up_study.NAME, "global_show_raw_gaze": True},
    ),
    # Fixations and samples by word number, which the word boxes give them.
    **{
        f"study · {name} · by word number": (
            VIEW_SCANPATH,
            {
                "data_source_choice": made_up_study.NAME,
                "single_animate": False,
                "global_x_field": "timestamp_ms",
                "global_y_field": "word_id",
                "global_show_raw_gaze": True,
                **state,
            },
        )
        for name, state in {
            "scanpath": {},
            "compare": {"single_compare_toggle": True},
            "Comparisons": {"single_subtab": _subtab("Comparisons")},
        }.items()
    },
    "study · corpus · Groups": (
        VIEW_CORPUS,
        {"data_source_choice": made_up_study.NAME, CORPUS_SUBTAB: "Groups"},
    ),
    # Groups with the made-up study stacked beside the sample data.
    **{
        f"corpus · datasets · {name}": (
            VIEW_CORPUS,
            {CORPUS_SUBTAB: "Groups"},
            {
                "corpus_compared_datasets": [made_up_study.NAME],
                "cmp_mode": "Split a field",
                "cmp_field": "dataset",
                "cmp_a": ["Sample data"],
                "cmp_b": [made_up_study.NAME],
                **then,
            },
        )
        for name, then in (
            ("Group means", {}),
            ("Difference word profile", {"cmp_view": "Difference word profile"}),
            ("one group", {"groups_compare": False}),
            (
                "filtered",
                {
                    _filter_key(made_up_study.NAME, "condition"): ["Reading"],
                    _filter_key(made_up_study.NAME, "trial_index"): (1, 3),
                },
            ),
        )
    },
    "compare · raw gaze · B the study": (
        VIEW_SCANPATH,
        {
            "single_compare_toggle": True,
            "global_show_raw_gaze": True,
            COMPARE_SOURCE_STATE_KEY: made_up_study.NAME,
        },
    ),
}

#: Work that runs on every rerun of a view today, each with why. It must keep
#: running there, so an entry is dropped once it stops.
UNCACHED: dict[str, dict[str, str]] = {}

#: The caches a figure is drawn through: a plot setting misses them by design.
FIGURE_CACHES = (
    "_cached_scanpath_figure",
    "_cached_comparison_figure",
    "_cached_scanpath_animation",
    "_cached_replay_view",
    "_cached_panel_figure",
)


class Work(Counter):
    """Counts of the work done, the most rows a figure's tables or its data
    work held, and the most gaze samples a builder was handed."""

    drawn_rows = 0
    drawn_samples = 0

    def reset(self) -> None:
        self.clear()
        self.drawn_rows = self.drawn_samples = 0

    def check_drawn_sizes(self) -> None:
        assert self.drawn_rows <= TRIAL_ROWS, (
            f"a figure drew from {self.drawn_rows} rows, more than a trial's"
        )
        assert self.drawn_samples <= TRIAL_SAMPLES, (
            f"a figure was handed {self.drawn_samples} gaze samples, more than "
            "two readings'"
        )


def _frame_rows(args, kwargs) -> int:
    """The most rows any DataFrame among a call's arguments holds."""
    frames = [a for a in (*args, *kwargs.values()) if isinstance(a, pd.DataFrame)]
    return max((len(frame) for frame in frames), default=0)


class _WorkRecorder:
    """Counts work into a `Work`; what runs inside a figure builder counts as
    that figure's drawing."""

    def __init__(self, calls: Work) -> None:
        self.calls = calls
        self.drawing: list[bool] = []

    def record(self, name: str, args=(), kwargs=None) -> None:
        if self.drawing:
            self.calls["drawing"] += 1
            self.calls.drawn_rows = max(
                self.calls.drawn_rows, _frame_rows(args, kwargs or {})
            )
        else:
            self.calls[name] += 1

    def _record_builder(self, name: str, args, kwargs) -> None:
        """Count a figure builder's call and the size of what it was handed."""
        calls = self.calls
        calls[name] += 1
        samples = kwargs.get("raw_gaze")
        tables = {k: v for k, v in kwargs.items() if k != "raw_gaze"}
        calls.drawn_rows = max(calls.drawn_rows, _frame_rows(args, tables))
        if isinstance(samples, pd.DataFrame):
            calls.drawn_samples = max(calls.drawn_samples, len(samples))

    def wrap(self, name, original, *, builder):
        drawing = self.drawing

        def counting(*args, **kwargs):
            if not builder:
                self.record(name, args, kwargs)
            else:
                self._record_builder(name, args, kwargs)
            drawing.append(builder)
            try:
                return original(*args, **kwargs)
            finally:
                drawing.pop()

        counting.__wrapped__ = original
        return counting


def _count_expensive_functions(monkeypatch, recorder: _WorkRecorder) -> None:
    """Patch every import of the data and figure functions to count calls."""
    for module, name in DATA_WORK + FIGURE_WORK:
        original = getattr(module, name)
        counting = recorder.wrap(name, original, builder=(module, name) in FIGURE_WORK)
        for loaded in list(sys.modules.values()):
            if getattr(loaded, name, None) is original:
                monkeypatch.setattr(loaded, name, counting)


def _count_cache_misses(monkeypatch, recorder: _WorkRecorder) -> None:
    """Patch Streamlit's cache-miss handler to count each miss by function."""
    real_miss = cache_utils.CachedFunc._handle_cache_miss

    def miss(self, cache, value_key, func_args, func_kwargs, *rest):
        recorder.record(
            f"miss in {self._info.func.__qualname__}", func_args, func_kwargs
        )
        return real_miss(self, cache, value_key, func_args, func_kwargs, *rest)

    monkeypatch.setattr(cache_utils.CachedFunc, "_handle_cache_miss", miss)


def _count_shared_builds(monkeypatch, recorder: _WorkRecorder) -> None:
    """Patch `data._shared_build` to count each frame-cache build by slot."""
    real_shared_build = data._shared_build

    def shared_build(ident, build, **kwargs):
        def counted_build():
            recorder.record(f"build {ident[1]}")
            return build()

        return real_shared_build(ident, counted_build, **kwargs)

    monkeypatch.setattr(data, "_shared_build", shared_build)


def _count_progress_reports(monkeypatch, recorder: _WorkRecorder) -> None:
    """Patch every import of `progress.report` to count calls by caller."""
    real_report = progress.report

    def report(*args, **kwargs):
        recorder.record(f"report in {sys._getframe(1).f_code.co_name}")
        return real_report(*args, **kwargs)

    for loaded in list(sys.modules.values()):
        if getattr(loaded, "report", None) is real_report:
            monkeypatch.setattr(loaded, "report", report)


@pytest.fixture()
def work(monkeypatch) -> Work:
    # `_drawn` opens the made-up study, which each process builds once. It is
    # built before the counters go in, so no test is charged for it.
    made_up_study.stored()
    calls = Work()
    recorder = _WorkRecorder(calls)
    _count_expensive_functions(monkeypatch, recorder)

    # The sample data's presence check is its registry entry's, which the
    # resolver asks on every run through the session's memo.
    sample = scanpath_studio.ui.dataset_registry.BUILTIN_DATASET_FILES[DEMO_CHOICE]
    checked = recorder.wrap(
        "sample_data_present", sample["files_present"], builder=False
    )
    monkeypatch.setitem(sample, "files_present", checked)

    _count_cache_misses(monkeypatch, recorder)
    _count_shared_builds(monkeypatch, recorder)
    _count_progress_reports(monkeypatch, recorder)
    return calls


def _drawn(view: str, state: dict, then: dict | None = None) -> AppTest:
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    made_up_study.open_in(at, select=False)
    for key, value in state.items():
        at.session_state[key] = value
    pin_view(at, view)
    at.run()
    if then:
        # A filter key written to session state, not through its widget's
        # callback, takes a second run to settle.
        for key, value in then.items():
            at.session_state[key] = value
        at.run()
        at.run()
    assert not at.exception, at.exception
    for key, value in (then or {}).items():
        assert at.session_state[key] == value, f"{key} did not hold"
    return at


def _rerun_does_no_work(view: str, work: Work, opened: dict | None = None) -> AppTest:
    """Draw ``view`` and rerun it; ``opened`` adds to the view's first-run
    state."""
    page, state, *then = VIEWS[view]
    at = _drawn(page, {**state, **(opened or {})}, *then)
    work.reset()
    at.run()
    assert not at.exception, at.exception
    known = UNCACHED.get(view, {})
    redone = {name: n for name, n in work.items() if name not in {*known, "drawing"}}
    assert not redone, f"a rerun with nothing changed redid: {redone}"
    stopped = set(known) - set(work)
    assert not stopped, f"no longer redone on a rerun; drop from UNCACHED: {stopped}"
    return at


@pytest.mark.timeout(300)
@pytest.mark.parametrize("view", VIEWS)
def test_a_rerun_that_changes_nothing_does_no_work(view, work):
    _rerun_does_no_work(view, work)


def test_an_unavailable_words_only_replay_is_not_rebuilt(work, monkeypatch):
    from scanpath_studio.figures import replay_frames

    monkeypatch.setattr(replay_frames, "word_regions", lambda *args, **kwargs: {})
    at = _rerun_does_no_work(
        "replay",
        work,
        {
            "global_highlight_current_word": True,
            "global_show_fixations": False,
            "global_show_saccades": False,
        },
    )
    assert any("Turn on Fixations" in message.value for message in at.info)


#: The views drawn again with the sample data where an installed copy finds
#: it: each table the demo reads, its raw gaze, and B's.
INSTALLED_VIEWS = [
    "scanpath",
    "compare · raw gaze",
    "corpus · Overview",
    "data · Overview",
]


@pytest.fixture(params=["downloaded", "not downloaded"])
def installed(request, monkeypatch, tmp_path) -> str:
    """The sample data as an installed copy finds it: never in the package,
    and in the per-user data home once downloaded."""
    package = tmp_path / "package" / "sample_data"
    package.mkdir(parents=True)
    monkeypatch.setattr(sample_store, "package_folder", lambda: package)
    monkeypatch.delenv(DOWNLOAD_DIR_ENV, raising=False)
    monkeypatch.setenv("SCANPATH_STUDIO_DATA_HOME", str(tmp_path / "home"))
    folder = sample_store.download_folder()
    if request.param == "downloaded":
        for name, path in sample_store.archive_files(_CHECKOUT_SAMPLE):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, folder / name)
        assert sample_store.sample_folder() == folder
    else:
        assert sample_store.sample_folder() is None
    return request.param


@pytest.mark.timeout(300)
@pytest.mark.parametrize("view", INSTALLED_VIEWS)
def test_a_rerun_in_an_installed_copy_does_no_work(view, installed, work):
    """The demo read from a downloaded copy, and before the download the demo's
    empty tables with the offer to fetch them: a rerun does no work in either.
    The demo is opened as a link or a restored session opens it: a fresh
    session without it opens the user's own dataset."""
    at = _rerun_does_no_work(view, work, {"data_source_choice": DEMO_CHOICE})
    offered = "sample data hasn't been downloaded yet" in " ".join(
        m.value for m in at.markdown
    )
    assert offered == (installed == "not downloaded")


@pytest.mark.timeout(300)
@pytest.mark.parametrize("view", [VIEW_SCANPATH, VIEW_CORPUS, VIEW_DATA])
def test_no_dataset_open_reads_nothing_and_a_rerun_does_no_work(
    view, work, monkeypatch
):
    """A desktop first visit opens with no dataset: it loads and draws
    nothing, and a rerun of it asks after no file again."""
    from scanpath_studio.shared.constants import NO_DATASET_CHOICE
    from scanpath_studio.ui.empty_start import OPEN_EMPTY_ENV

    monkeypatch.setenv(OPEN_EMPTY_ENV, "1")
    at = _drawn(view, {})
    assert at.session_state["data_source_choice"] == NO_DATASET_CHOICE
    presence = {"sample_data_present", *(name for _, name in PRESENCE_CHECKS)}
    loaded = {
        name: n
        for name, n in work.items()
        if name in {name for _, name in DATA_WORK + FIGURE_WORK} - presence
        or name.startswith("build ")
    }
    # The Data page's Dataset library counts the hand-drawn samples it holds.
    if view == VIEW_DATA:
        loaded.pop("trial_keys", None)
    assert not loaded, f"opening with no dataset loaded or drew: {loaded}"
    work.reset()
    at.run()
    assert not at.exception, at.exception
    redone = {name: n for name, n in work.items() if name != "drawing"}
    assert not redone, f"a rerun with nothing changed redid: {redone}"


@pytest.mark.timeout(300)
def test_a_rerun_of_the_dataset_library_does_no_work(work):
    """The Dataset library states every public corpus' status from what the
    session already found: its files are checked once, not on every rerun."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    pin_data_view(at, section=DATA_LIBRARY)
    at.run()
    assert not at.exception, at.exception
    checks = {"sample_data_present", *(name for _, name in PRESENCE_CHECKS)}
    assert all(work[name] for name in checks), "nothing was checked"
    work.reset()
    # AppTest does not echo the selected tab, so the library is asked for again.
    pin_data_view(at, section=DATA_LIBRARY)
    at.run()
    assert not at.exception, at.exception
    redone = {name: n for name, n in work.items() if name != "drawing"}
    assert not redone, f"a rerun with nothing changed redid: {redone}"


@pytest.mark.timeout(300)
def test_a_rerun_of_computed_per_text_rates_does_no_work(tmp_path, monkeypatch, work):
    """Per text's rates measured from the fixations (a dataset with no flags,
    the computed measures on) are measured once, not on every rerun."""
    from scanpath_studio.shared.constants import EXPERIMENTAL_ENV_VAR

    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    monkeypatch.setenv(EXPERIMENTAL_ENV_VAR, "1")
    words, fixations = (
        frame[frame["part"].eq("Paragraph")].drop(columns=["part", "screen_index"])
        for frame in data.read_sample_tables()
    )
    words = words.drop(
        columns=[c for c in words.columns if "SKIP" in c or "REGRESSION" in c]
    )
    api.add_dataset("No flags", words, fixations)
    at = _drawn(
        VIEW_CORPUS,
        {CORPUS_SUBTAB: "Per text", "ptext_view": "Skip / regression rate"},
    )
    assert at.session_state["data_source_choice"] == "No flags"
    assert "Computed from the fixations" in " ".join(c.value for c in at.caption)
    work.reset()
    at.run()
    assert not at.exception, at.exception
    redone = {name: n for name, n in work.items() if name != "drawing"}
    assert not redone, f"a rerun with nothing changed redid: {redone}"


#: The views a plot setting redraws: each builder, and the narrowed pools.
REDRAWN = [
    "scanpath",
    "replay",
    "compare",
    "compare · raw gaze",
    "scanpath · Comparisons",
    "scanpath · trial metadata filter",
    "compare · B filtered",
    "compare · B filtered · raw gaze",
    "compare · C filtered",
]


@pytest.mark.timeout(300)
@pytest.mark.parametrize("view", REDRAWN)
def test_a_plot_setting_only_redraws_the_figure(view, work):
    # The figure caches outlive a test, so one drawn earlier in this process
    # could answer this redraw from memory and measure nothing.
    for name in FIGURE_CACHES:
        getattr(tabs, name).clear()
    at = _drawn(*VIEWS[view])
    work.reset()
    at.session_state["global_saccade_width"] = 3.5
    at.run()
    assert not at.exception, at.exception
    figure = {name for _module, name in FIGURE_WORK} | {"drawing"}
    figure |= {f"miss in {name}" for name in FIGURE_CACHES}
    redone = {name: n for name, n in work.items() if name not in figure}
    assert not redone, f"a plot setting redid data work: {redone}"
    # The redraw is what puts a builder's own tables on the scale.
    assert work.keys() & {name for _module, name in FIGURE_WORK}, "nothing redrew"
    work.check_drawn_sizes()


@pytest.mark.timeout(300)
@pytest.mark.parametrize("panel", ["Fixations", "AOIs"])
def test_picking_and_styling_items_draws_no_new_figure(panel, work):
    """The marks on screen are the browser's own; only Export draws them in."""
    from scanpath_studio.ui.data_panel import TABLE_KEYS

    at = _drawn(VIEW_SCANPATH, {"single_data_panel": panel})
    for changed in (
        {TABLE_KEYS[panel]: {"selection": {"rows": [1, 2], "columns": []}}},
        {"global_selected_fixation_color": "#123456"},
        {"global_selected_word_style": "Underline"},
    ):
        work.reset()
        for key, value in changed.items():
            at.session_state[key] = value
        at.run()
        assert not at.exception, at.exception
        redone = {name: n for name, n in work.items() if name != "drawing"}
        assert not redone, f"{changed} redid: {redone}"


@pytest.mark.timeout(300)
def test_highlighting_flagged_fixations_draws_only_on_a_change(work):
    """The columns that a highlight reads are joined on every rerun, and give
    the same figure until an annotation changes."""
    from scanpath_studio.dataio.annotations import ANNOTATIONS_STATE_KEY

    at = _drawn(VIEW_SCANPATH, {"global_fixclass_flagged_mode": "Highlight"})
    shown = at.session_state["_share_selection"]
    reading = (shown["participant_id"], shown["trial_id"])

    def flag(*ids: str) -> None:
        marks = [
            {"fixation_id": i, "eye": None, "flagged": True, "tags": []} for i in ids
        ]
        entry = {"star": False, "tags": [], "note": "", "fixations": marks}
        at.session_state[ANNOTATIONS_STATE_KEY] = {reading: entry}
        # An entry written to session state takes a second run to settle.
        at.run()
        at.run()
        assert not at.exception, at.exception

    flag("3")
    work.reset()
    at.run()
    redone = {name: n for name, n in work.items() if name != "drawing"}
    assert not redone, f"an unchanged rerun redid: {redone}"
    flag("3", "5")
    assert work["make_scanpath_figure"] == 1


def _hashed_and_grouped(monkeypatch) -> dict[str, list[int]]:
    """The rows of every frame hashed or whose reading keys are grouped from
    now on, by the function that did it."""
    sizes: dict[str, list[int]] = {}
    for name in ("_compute_frame_fingerprint", "_group_key_codes"):
        real = getattr(data, name)

        def counted(frame, *args, _name=name, _real=real):
            sizes.setdefault(_name, []).append(len(frame))
            return _real(frame, *args)

        monkeypatch.setattr(data, name, counted)
    return sizes


def _assert_nothing_large(sizes: dict[str, list[int]]) -> None:
    large = {name: n for name, n in sizes.items() if max(n) > TRIAL_ROWS}
    assert not large, f"a rerun hashed or grouped frames of these sizes: {large}"


@pytest.mark.timeout(300)
@pytest.mark.parametrize("view", VIEWS)
def test_a_rerun_hashes_or_groups_no_frame_larger_than_a_trial(view, monkeypatch):
    """A corpus-sized frame is keyed by where it came from (its loader, its
    cache slot, the step that derived it), so a rerun neither hashes it nor
    groups its reading keys again."""
    at = _drawn(*VIEWS[view])
    sizes = _hashed_and_grouped(monkeypatch)
    at.run()
    assert not at.exception, at.exception
    _assert_nothing_large(sizes)


def _edited_with_counts(monkeypatch, root: Path, *tables, x: str, **more) -> AppTest:
    """The dataset ``study`` added from ``tables`` and ``more``
    (`api.add_dataset`), as a restart restores it, and ✏️ Edit dataset open on
    it with Fixations X changed to ``x`` and its counts shown."""
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    api.add_dataset("study", *tables, **more)
    session: dict = {}
    assert persistence.restore_state(session, root)
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "0")
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    for key, value in session.items():
        at.session_state[key] = value
    at.session_state[DATASET_EDITOR_OPEN_KEY] = True
    pin_data_view(at)
    at.run()
    at.selectbox(key=editor_key(at, "remap_study_fixations_x")).set_value(x).run()
    at.button(key="remap_preview_census_study").click().run()
    assert not at.exception, at.exception
    assert dataset_editor._PREVIEW_CENSUS_KEY in at.session_state
    return at


@pytest.fixture()
def counted_edit(tmp_path, monkeypatch) -> AppTest:
    """The demo added with a copy of its files, raw gaze included, and its
    editor showing the counts of another Fixations X."""
    samples = Path(api.__file__).parent / "sample_data"
    return _edited_with_counts(
        monkeypatch,
        tmp_path / "cache",
        samples / "ia.csv",
        samples / "fixations.csv",
        raw_gaze=samples / "raw_gaze.parquet",
        x="CURRENT_FIX_Y",
    )


@pytest.mark.timeout(300)
def test_a_rerun_of_the_editor_showing_counts_does_no_work(
    counted_edit, work, monkeypatch
):
    """The editor of a dataset that kept its files, its counts shown, reruns
    from what it read: no data work, and nothing corpus-sized hashed or
    grouped."""
    work.reset()
    sizes = _hashed_and_grouped(monkeypatch)
    counted_edit.run()
    assert not counted_edit.exception, counted_edit.exception
    assert not work, f"a rerun with nothing changed redid: {dict(work)}"
    _assert_nothing_large(sizes)


@pytest.mark.timeout(300)
def test_counts_are_let_go_when_the_editor_leaves_the_page(counted_edit, monkeypatch):
    """Away from the 🗂️ Data page the counts and what they read are dropped,
    so coming back asks for them again; the reading keys of the mapping in
    force are kept, so counting again does not make them again."""
    from tests.test_remap import _held_conversions

    pin_view(counted_edit, VIEW_SCANPATH)
    counted_edit.run()
    assert not counted_edit.exception, counted_edit.exception
    assert dataset_editor._PREVIEW_CENSUS_KEY not in counted_edit.session_state
    assert _held_conversions(counted_edit) == 0
    pin_data_view(counted_edit)
    counted_edit.run()
    assert not counted_edit.exception, counted_edit.exception
    keyed: list = []
    monkeypatch.setattr(dataset_editor, "reading_keys", lambda *a: keyed.append(a))
    counted_edit.button(key="remap_preview_census_study").click().run()
    assert not counted_edit.exception, counted_edit.exception
    assert keyed == []


def _cancelled(at: AppTest) -> AppTest:
    """``at`` after ✕ Cancel on its changed editor, confirmed."""
    at.button(key="dataset_editor_close").click().run()
    at.button(key="dataset_editor_leave_confirm").click().run()
    assert not at.exception, at.exception
    return at


@pytest.mark.timeout(300)
def test_what_an_edit_made_from_the_copy_goes_when_it_ends(counted_edit):
    """✕ Cancel ends the edit, and the reading keys of the mapping in force
    and the screen estimated go with it: they are kept only for the edit's
    return to the page."""
    counted_edit.button(key="edit_study_setup_reestimate_btn").click().run()
    assert not counted_edit.exception, counted_edit.exception
    slots = (dataset_editor._KEPT_KEYS_SLOT, dataset_editor._KEPT_ESTIMATE_SLOT)
    assert all(s in counted_edit.session_state[data._FRAME_CACHE_KEY] for s in slots)
    held = _cancelled(counted_edit).session_state[data._FRAME_CACHE_KEY]
    assert not any(slot in held for slot in slots)


@pytest.mark.timeout(300)
def test_the_counts_of_a_dataset_without_a_copy_stay_asked_for(tmp_path, monkeypatch):
    """A dataset added from frames keeps no copy, and its counts come from its
    stored frames: leaving the 🗂️ Data page keeps them asked for, until the
    edit ends."""
    at = _edited_with_counts(monkeypatch, tmp_path / "cache", _WORDS, _FIXATIONS, x="y")
    pin_view(at, VIEW_SCANPATH)
    at.run()
    pin_data_view(at)
    at.run()
    assert not at.exception, at.exception
    assert dataset_editor._PREVIEW_CENSUS_KEY in at.session_state
    # The request names a mapping, not the dataset: it ends with the edit.
    assert dataset_editor._PREVIEW_CENSUS_KEY not in _cancelled(at).session_state


def _restored_study(monkeypatch, root: Path) -> dict:
    """The demo added as the dataset ``study`` (`api.add_dataset`), as the
    next session restores it."""
    samples = Path(api.__file__).parent / "sample_data"
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(root))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    api.add_dataset("study", samples / "ia.csv", samples / "fixations.csv")
    session: dict = {}
    assert persistence.restore_state(session, root)
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "0")
    return session


@pytest.mark.timeout(300)
@pytest.mark.parametrize("view", ["scanpath", "corpus · Overview", "data · Overview"])
def test_a_restored_dataset_is_never_hashed(view, tmp_path, monkeypatch):
    """A stored dataset's tables are named by the files they were read from:
    neither its first run in a new session nor a rerun hashes them, or any
    frame larger than a trial."""
    session = _restored_study(monkeypatch, tmp_path / "cache")
    stored = session["_datasets"]["study"]
    tables = {id(stored[k]) for k in ("words", "fixations")}
    hashed: dict[int, int] = {}
    real = data._compute_frame_fingerprint

    def counted(frame):
        hashed[id(frame)] = len(frame)
        return real(frame)

    monkeypatch.setattr(data, "_compute_frame_fingerprint", counted)
    page, state = VIEWS[view][:2]
    at = _drawn(page, {**session, **state, "data_source_choice": "study"})
    sizes = _hashed_and_grouped(monkeypatch)
    at.run()
    assert not at.exception, at.exception
    assert at.session_state["_datasets"]["study"]["words"] is stored["words"]
    assert not tables & set(hashed), "a restored table was hashed"
    assert max(hashed.values(), default=0) <= TRIAL_ROWS, sorted(hashed.values())
    _assert_nothing_large(sizes)


def test_the_one_group_frames_are_let_go_when_two_groups_are_compared():
    """The one-group views keep their group's frames between reruns, and
    drop them once Compare two groups is back on; a group of everyone keeps
    no copy of the pool at all."""
    from scanpath_studio.dataio.data import _FRAME_CACHE_KEY

    page, state, then = VIEWS["corpus · One group · Distributions"]
    at = _drawn(page, state, then)
    store = at.session_state[_FRAME_CACHE_KEY]
    assert corpus_tab._ONE_GROUP_SLOT in store
    at.session_state["groups_compare"] = True
    at.run()
    assert not at.exception, at.exception
    assert corpus_tab._ONE_GROUP_SLOT not in at.session_state[_FRAME_CACHE_KEY]


def test_the_compared_datasets_are_let_go_once_none_is_picked():
    """The stacked pool and the other datasets' tables are kept between
    reruns while a dataset is compared, and dropped once none is."""
    from scanpath_studio.dataio.data import _FRAME_CACHE_KEY

    # The sample data is the dataset added here: only a built-in dataset's
    # tables are kept in a slot of their own.
    page, state, then = VIEWS["corpus · datasets · Group means"]
    at = _drawn(
        page,
        {**state, "data_source_choice": made_up_study.NAME},
        {
            **then,
            "corpus_compared_datasets": [DEMO_CHOICE],
            "cmp_a": [made_up_study.NAME],
            "cmp_b": ["Sample data"],
        },
    )
    slots = (
        "corpus_compared_pool",
        "corpus_compared_source",
        "corpus_compared_filter_options",
    )

    def held():
        return {
            slot
            for name in at.session_state[_FRAME_CACHE_KEY]
            for slot in slots
            if isinstance(name, str) and name.startswith(slot)
        }

    assert held() == set(slots)
    at.session_state["corpus_compared_datasets"] = []
    at.run()
    assert not at.exception, at.exception
    assert not held()


def test_a_group_of_every_row_is_the_pool_itself():
    words = _WORDS.head(5)
    assert corpus_tab._group_rows(words, {}) is words
    some = {"participant_id": [str(words["participant_id"].iloc[0])]}
    picked = corpus_tab._group_rows(_WORDS, some)
    assert picked is not _WORDS
    assert len(picked) < len(_WORDS)


def test_a_rerun_with_a_raw_gaze_upload_detects_its_columns_once():
    """The optional Raw gaze uploader's mapping is detected once per upload:
    detection reads a sample report's gaze cells, and the uploader is drawn on
    every rerun."""
    from streamlit.testing.v1 import AppTest

    def script():
        import io
        from unittest import mock

        import streamlit as st
        from streamlit.delta_generator import DeltaGenerator

        from scanpath_studio.ui import app

        body = (
            b"RECORDING_SESSION_LABEL,TRIAL_INDEX,TIMESTAMP,AVERAGE_GAZE_X,"
            b"AVERAGE_GAZE_Y,RIGHT_GAZE_X,RIGHT_GAZE_Y\n"
            b"p1,1,0,.,.,10.0,5.0\np1,1,2,.,.,11.0,5.0\n"
        )

        class Upload(io.BytesIO):
            name = "samples.csv"
            file_id = "samples.csv"
            size = len(body)

        real = app.propose_raw_gaze_schema

        def counted(frame):
            st.session_state["proposals"] = st.session_state.get("proposals", 0) + 1
            return real(frame)

        with (
            mock.patch.object(
                DeltaGenerator, "file_uploader", lambda *a, **k: Upload(body)
            ),
            mock.patch.object(app, "propose_raw_gaze_schema", counted),
        ):
            gaze = app.load_raw_gaze_data(
                "custom", host=st.container(), notices=st.container()
            )
        st.write(f"rows={len(gaze)}")

    at = AppTest.from_function(script).run(timeout=60)
    assert not at.exception, at.exception
    at.run(timeout=60)
    assert not at.exception, at.exception
    assert "rows=2" in [m.value for m in at.markdown]
    assert at.session_state["proposals"] == 1


@pytest.mark.timeout(300)
def test_a_rerun_with_one_eye_chosen_does_no_work(tmp_path, monkeypatch, work):
    """The chosen eye's fixations are worked out once and named by where they
    came from, so a rerun neither narrows nor hashes the dataset again."""
    monkeypatch.setenv(persistence.STATE_DIR_ENV_VAR, str(tmp_path / "cache"))
    monkeypatch.setenv(persistence.PERSIST_ENV_VAR, "1")
    words, fixations = (
        frame[frame["part"].eq("Paragraph")].drop(columns=["part", "screen_index"])
        for frame in data.read_sample_tables()
    )
    eye = next(c for c in ("EYE_TRACKED", "EYE_USED") if c in fixations.columns)
    binocular = pd.concat(
        [fixations.assign(**{eye: "LEFT"}), fixations.assign(**{eye: "RIGHT"})],
        ignore_index=True,
    )
    api.add_dataset("Both eyes", words, binocular)
    at = _drawn(VIEW_SCANPATH, {}, {"single_eye": "L"})
    assert at.session_state["data_source_choice"] == "Both eyes"
    work.reset()
    sizes = _hashed_and_grouped(monkeypatch)
    at.run()
    assert not at.exception, at.exception
    redone = {name: n for name, n in work.items() if name != "drawing"}
    assert not redone, f"a rerun with nothing changed redid: {redone}"
    _assert_nothing_large(sizes)
