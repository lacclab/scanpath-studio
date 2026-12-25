---
paths:
  - "scanpath_studio/data.py"
  - "scanpath_studio/data_fields.py"
  - "scanpath_studio/column_names.py"
  - "scanpath_studio/multipart.py"
  - "scanpath_studio/metadata.py"
  - "scanpath_studio/dataset_store.py"
  - "scanpath_studio/measures.py"
  - "scanpath_studio/datasets.py"
  - "scanpath_studio/corpora.py"
  - "scanpath_studio/corpus_spec.py"
  - "scanpath_studio/potec.py"
  - "scanpath_studio/onestop.py"
  - "scanpath_studio/meco.py"
  - "scanpath_studio/sample_store.py"
  - "scanpath_studio/eyelink.py"
  - "scanpath_studio/annotations.py"
  - "scanpath_studio/dataset_identity.py"
  - "scanpath_studio/persistence.py"
  - "scanpath_studio/experimental_setup.py"
  - "scanpath_studio/update_sample_data.py"
  - "scanpath_studio/synthetic.py"
  - "scanpath_studio/api.py"
  - "scanpath_studio/caller_frames.py"
  - "scanpath_studio/trial_picker.py"
  - "scanpath_studio/readings.py"
  - "scanpath_studio/data_health.py"
  - "scanpath_studio/study_checks.py"
  - "tests/synthetic_data.py"
  - "scanpath_studio/constants.py"
  - "scanpath_studio/app.py"
  - "scanpath_studio/dataset_setup.py"
  - "scanpath_studio/comparisons_tab.py"
  - "scanpath_studio/corpus_tab.py"
  - "scanpath_studio/analysis_pool.py"
  - "scanpath_studio/tabs.py"
  - "scanpath_studio/data_page.py"
  - "scanpath_studio/dataset_editor.py"
  - "scanpath_studio/dataset_overview.py"
  - "scanpath_studio/url_state.py"
  - "scanpath_studio/controls.py"
  - "scanpath_studio/trial_filters_ui.py"
  - "scanpath_studio/wizard.py"
  - "scanpath_studio/uploads.py"
  - "scanpath_studio/mapping_ui.py"
  - "scanpath_studio/data_source.py"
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
  carries the two L1 readers' recorded EyeLink gaze positions for every screen
  of all 24 readings. Extract samples within each screen's interest period in
  its fixation report and subtract the trial start time to share the fixation
  clock; the samples carry the screen's `part` and `screen_index`. Keep
  every recorded tick, including missing x/y values, pupil area in tracker
  units and the tracked eye. A sample without a position has a missing pupil
  value, not EyeLink's 0 (`update_sample_data.without_lost_pupil`).

The checklist form of these rules — the diff that triggers each, the check, and
the bug behind it — is in [`REVIEW.md`](../../REVIEW.md).
