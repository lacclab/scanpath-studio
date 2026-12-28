---
paths:
  - "scanpath_studio/dataio/data.py"
  - "scanpath_studio/dataio/data_fields.py"
  - "scanpath_studio/dataio/column_names.py"
  - "scanpath_studio/dataio/multipart.py"
  - "scanpath_studio/dataio/metadata.py"
  - "scanpath_studio/dataio/dataset_store.py"
  - "scanpath_studio/analysis/measures.py"
  - "scanpath_studio/dataio/datasets.py"
  - "scanpath_studio/dataio/corpora.py"
  - "scanpath_studio/dataio/corpus_spec.py"
  - "scanpath_studio/dataio/potec.py"
  - "scanpath_studio/dataio/onestop.py"
  - "scanpath_studio/dataio/meco.py"
  - "scanpath_studio/dataio/sample_store.py"
  - "scanpath_studio/dataio/eyelink.py"
  - "scanpath_studio/dataio/annotations.py"
  - "scanpath_studio/dataio/dataset_identity.py"
  - "scanpath_studio/dataio/persistence.py"
  - "scanpath_studio/dataio/experimental_setup.py"
  - "scanpath_studio/dataio/update_sample_data.py"
  - "scanpath_studio/dataio/synthetic.py"
  - "scanpath_studio/api.py"
  - "scanpath_studio/dataio/caller_frames.py"
  - "scanpath_studio/ui/trial_picker.py"
  - "scanpath_studio/dataio/readings.py"
  - "scanpath_studio/dataio/data_health.py"
  - "scanpath_studio/dataio/study_checks.py"
  - "tests/synthetic_data.py"
  - "scanpath_studio/shared/constants.py"
  - "scanpath_studio/ui/app.py"
  - "scanpath_studio/ui/dataset_setup.py"
  - "scanpath_studio/ui/comparisons_tab.py"
  - "scanpath_studio/ui/corpus_tab.py"
  - "scanpath_studio/ui/analysis_pool.py"
  - "scanpath_studio/ui/tabs.py"
  - "scanpath_studio/ui/data_page.py"
  - "scanpath_studio/ui/dataset_editor.py"
  - "scanpath_studio/dataio/dataset_overview.py"
  - "scanpath_studio/ui/url_state.py"
  - "scanpath_studio/ui/controls.py"
  - "scanpath_studio/ui/trial_filters_ui.py"
  - "scanpath_studio/ui/wizard.py"
  - "scanpath_studio/ui/uploads.py"
  - "scanpath_studio/ui/mapping_ui.py"
  - "scanpath_studio/ui/data_source.py"
---

# Data

- **Carry `column_names` through every rewrite of `_datasets[name]`**, and show
  column names through the map. The API's frames use the dataset's own names;
  package code reading them passes `names="canonical"`.
- **A trial filter decides readings, never rows of one table** — see AGENTS.md → *Trial
  annotations & filtering*.
- **One trial pool, the union, on every surface**: a trial is listed when any
  table has it, and a table that lacks it draws as an empty layer
  (`data.trial_pool`; `trial_picker.combo_source` in the app).
- **Raw gaze can be a dataset's only table**; nothing derives fixations from
  samples, and the Raw gaze layer then turns on by default.
- **Column auto-detection** (`data.pick_column`) ignores case and separators
  and one trailing unit block (`Fixation Duration [ms]` == `fixation_duration`),
  so a field's `candidates` (`data_fields`) hold only distinct conventions. A
  whole-token match (`AOI_LEFT`) is taken only when exactly one column
  survives it.
- **`*` on a mapping field means exactly "validation blocks without it"**
  (`Field.required`, or a group of `data_fields.ALTERNATIVES`). Without X/Y,
  fixations whose Word IDs name no word of their trial are refused
  (`harmonize_frames` → `UnplacedFixationsError`).
- **pandas joins NaN to NaN** in `merge` and `Series.map(dict)`: drop missing
  keys before any lookup keyed on a word id.
- **Trial ID** follows the selected columns in all three tables. Use
  multiple columns when needed to identify a trial within a reader.
  Only an explicitly stored legacy base ID can identify a legacy alias.
- **A built-in dataset's recording setup is an override, never an edit of the
  corpus** (`constants.DATASET_SETUP_OVERRIDES_KEY`); a share link elides it
  against the source's screen.
- **Every fingerprint is exact** — a frame hashed in full or named by its source
  (`data.stamp_source` / `adopt_source`, `frame_cache`, `assign_derived`,
  `assign_new`, the files a restore read), never sampled. A new large per-rerun
  frame needs one, or it is hashed every run. A table put in `_datasets` arrives
  named, since nothing names the store on a rerun: a new way in adds a case to
  `TestEveryWayIntoTheStoreNamesItsTables` (`tests/test_frame_cache.py`).
- **The sample data is not in the package.** The repository keeps it under
  `sample_data/`; an installed copy downloads it on first use
  (`sample_store.sample_folder`: the package folder, then the download, else
  `None`). The API and the CLI download (`datasets.download_sample_data`); the
  app never does on its own, since the first visit opens the demo: it offers
  the download. Changed sample files fail `tests/test_sample_data_download.py`
  until `scripts/build_sample_data_archive.py`'s archive is published under a
  new `sample_store.ARCHIVE_TAG` and its SHA-256 and size are pinned.
- The demo's `raw_gaze.parquet` (Parquet only: no CSV copy anywhere)
  carries the four L1 readers' recorded EyeLink gaze positions for every screen
  of all 36 readings. Extract samples within each screen's interest period in
  its fixation report and subtract the trial start time to share the fixation
  clock; the samples carry the screen's `part`, `screen_index` and
  `combined_screen`. Keep
  every recorded tick, including missing x/y values, pupil area in tracker
  units and the tracked eye. A sample without a position has a missing pupil
  value, not EyeLink's 0 (`update_sample_data.without_lost_pupil`).

- **A combined screen repeats other screens' rows.** The demo's `QA` screen is
  its Questions and Answers screens as one period, so its rows are marked
  `combined_screen` (`multipart.COMBINED_SCREEN`). Whatever adds up or pools a
  trial's screens passes its tables through `multipart.counted_once`
  (`data.separate_screens` in the app, which names the result for the caches).
  `data._trial_order` numbers a combined screen's fixations from its first
  one's place in the trial, without moving the separate screens' numbers.

The checklist form of these rules — the diff that triggers each, the check, and
the bug behind it — is in [`REVIEW.md`](../../REVIEW.md).
