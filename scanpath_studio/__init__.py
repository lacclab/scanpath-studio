"""Streamlit workbench + headless API for scanpath visualization."""

from __future__ import annotations

from typing import Any as _Any

from .dataio.corpus_keys import LOADER_MODULES as _CORPUS_LOADERS

__all__ = [
    "AllTrials",
    "AnnotationsWriteResult",
    "CompareScanpath",
    "ExportOptions",
    "OneParticipant",
    "OneText",
    "OneTrial",
    "ScanpathData",
    "SomeTrials",
    "__version__",
    "add_annotations",
    "add_dataset",
    "animate_scanpath",
    "app_link",
    "attach_stimulus_images",
    "build_authored_scanpath",
    "bundle_code",
    "cache_status",
    "check_for_updates",
    "choose_eye",
    "cite",
    "clear_cache",
    "combine_datasets",
    "compare_scanpaths",
    "download_sample_data",
    "export_bundle",
    "figure_code",
    "figure_from_settings",
    "figure_options",
    "list_screens",
    "list_texts",
    "list_trials",
    "load_authored_scanpath",
    "load_participant_metadata",
    "load_raw_gaze",
    "load_sample_data",
    "load_sample_raw_gaze",
    "load_scanpath_data",
    "load_text_metadata",
    "load_trial_metadata",
    "main",
    "plot_analysis_recipe",
    "plot_corpus_figure",
    "plot_scanpath",
    "propose_schema",
    "publication_figure",
    "read_annotations",
    "remove_dataset",
    "render_trial_screens",
    "run_analysis_recipe",
    "sample_reading_draft",
    "save_figure",
    "save_figure_layers",
    "save_panel_proof",
    "save_publication",
    "version_info",
    "write_annotations",
]
# The release this tree descends from: the number `/release` bumps (with
# CITATION.cff), `pyproject.toml` builds with, and publish.yml checks a tag
# against. `__version__` is the exact build, worked out from it lazily
# (build_info.py) — "0.35.0" at the release itself,
# "0.35.0.post3+g8f18219" three commits after it.
__release__ = "0.55.3"

# Public headless API (`api`, and the dataset loaders below). Resolved lazily so
# `import scanpath_studio` stays cheap and doesn't pull in pandas/plotly/
# streamlit until first use.
# The app's own computed measures are experimental
# (`constants.computed_measures_enabled`): importable, but not advertised —
# they raise without SCANPATH_EXPERIMENTAL=1.
_HELD_BACK_EXPORTS = frozenset(
    {
        "alignment_sensitivity",
        "analysis_tables",
        "compute_word_metrics",
        "preprocess_data",
        "reader_summary",
        "trial_summary",
    }
)
# The EyeLink import is experimental too (`constants.eyelink_import_enabled`):
# its entries resolve, and raise without SCANPATH_EXPERIMENTAL=1, but are not
# listed.
_HELD_BACK_EXPORTS |= {"add_eyelink_dataset", "import_eyelink", "load_eyelink"}
# The data checks are experimental too (`constants.data_checks_enabled`):
# `check_data_health` resolves, and raises without SCANPATH_EXPERIMENTAL=1, but
# is not listed.
_HELD_BACK_EXPORTS |= {"check_data_health"}
# `load_multipleye` is experimental too (`constants.multipleye_format_enabled`):
# it resolves, and raises without SCANPATH_EXPERIMENTAL=1, but is not listed.
#: The dataset loaders and the module each is in.
_DATASET_EXPORTS = {
    "download_sample_data": "dataio.datasets",
    "load_multipleye": "dataio.datasets",
    # What the code the app copies needs besides the API: served here, so that
    # code never names a module, but not listed.
    "load_synthetic_data": "dataio.synthetic",
    "Provenance": "dataio.experimental_setup",
    "SetupSnapshot": "dataio.experimental_setup",
}
if _conflicts := _CORPUS_LOADERS.keys() & (
    set(__all__) | _HELD_BACK_EXPORTS | _DATASET_EXPORTS.keys()
):
    raise ValueError(
        f"Corpus loaders would replace existing exports: {sorted(_conflicts)}"
    )
_DATASET_EXPORTS.update(_CORPUS_LOADERS)
__all__.extend(_CORPUS_LOADERS)
__all__.sort()

# What an export bundle takes: its options, and the trials their scope names.
_BUNDLE_EXPORTS = frozenset(
    {
        "AllTrials",
        "ExportOptions",
        "OneParticipant",
        "OneText",
        "OneTrial",
        "SomeTrials",
    }
)
_API_EXPORTS = (
    (frozenset(__all__) | _HELD_BACK_EXPORTS)
    - {"__version__", "main"}
    - _DATASET_EXPORTS.keys()
    - _BUNDLE_EXPORTS
)


def __getattr__(name: str) -> _Any:  # noqa: ANN401 — a lazy export of any type
    if name == "__version__":
        from .shared.build_info import build_info

        # Worked out once (it may run `git describe`), then a plain attribute.
        globals()["__version__"] = build_info().version
        return globals()["__version__"]
    if name in _API_EXPORTS:
        from . import api

        return getattr(api, name)
    if name in _DATASET_EXPORTS:
        from importlib import import_module

        return getattr(import_module(f".{_DATASET_EXPORTS[name]}", __name__), name)
    if name in _BUNDLE_EXPORTS:
        # `api` first: it quiets Streamlit's warnings for a script with no app.
        from . import api
        from .figures import export

        return getattr(export, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


def main() -> None:
    """The app's Streamlit script body. To open the app, run `scanpath-studio`;
    from Python, use the headless API instead."""
    from .ui.app import main as _main

    _main()
