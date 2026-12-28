---
paths:
  - "scanpath_studio/ui/data_source.py"
  - "scanpath_studio/analysis/aggregation.py"
  - "scanpath_studio/ui/trial_picker.py"
  - "scanpath_studio/dataio/readings.py"
  - "scanpath_studio/figures/compared_readings.py"
  - "scanpath_studio/analysis/similarity.py"
  - "scanpath_studio/ui/controls.py"
  - "scanpath_studio/ui/trial_filters_ui.py"
  - "scanpath_studio/dataio/experimental_setup.py"
  - "scanpath_studio/figures/plots.py"
  - "scanpath_studio/api.py"
  - "scanpath_studio/cli.py"
  - "scanpath_studio/ui/comparisons_tab.py"
  - "scanpath_studio/ui/tabs.py"
  - "scanpath_studio/ui/app.py"
  - "scanpath_studio/ui/dataset_setup.py"
  - "scanpath_studio/ui/url_state.py"
  - "scanpath_studio/shared/session_keys.py"
---

# Compare

- **Scanpath B's id is namespaced only in the frames handed to the figure
  builders** (`readings.qualify_for_compare`), since two corpora can share
  a `(participant_id, trial_id)`. Inside a figure it is a label — the API's
  default trace and panel names, a `participant_id` hover value; the app
  composes B's legend name from the raw id. Anything that names B as an
  identifier (share link, settings file, snippet, filename, chip, title
  placeholder) takes the raw id (`compare_meta["raw_participant"]`, the API's
  `trial_b`, the CLI's `--compare-participant`), and no table or file is
  written from the namespaced frames.
- **Corpus Analysis' Groups stack whole datasets** (`aggregation.combine_datasets`),
  a different rule: there the other datasets' participants *are* the qualified
  ids, in the tables and CSVs too, beside a `dataset` column, because a
  group mean must count two studies' `p01` as two readers. The open dataset
  keeps its raw ids, which its metadata, annotations and trial filters key on.
  A recipe replays the stack from the datasets' names (`compared_datasets`).
- **Overlay and co-animation across datasets need equal canvases**
  (`experimental_setup.setups_comparable`): the app falls back to side by side,
  the API raises `IncomparableScreensError`, the CLI exits.
- **Filter helpers are prefix-scoped**: B's use `cmp`, and
  `trial_filters_ui.FILTER_PREFIXES` keeps clearing A's from wiping B's.

The checklist form of these rules — the diff that triggers each, the check, and
the bug behind it — is in [`REVIEW.md`](../../REVIEW.md).
