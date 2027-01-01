---
paths:
  - "scanpath_studio/ui/loading.py"
  - "scanpath_studio/shared/progress.py"
  - "scanpath_studio/ui/comparisons_tab.py"
  - "scanpath_studio/ui/corpus_tab.py"
  - "scanpath_studio/ui/analysis_pool.py"
  - "scanpath_studio/ui/tabs.py"
  - "scanpath_studio/ui/data_page.py"
  - "scanpath_studio/ui/dataset_editor.py"
  - "scanpath_studio/dataio/dataset_overview.py"
  - "scanpath_studio/ui/app.py"
  - "scanpath_studio/ui/dataset_setup.py"
  - "scanpath_studio/ui/dataset_registry.py"
  - "scanpath_studio/dataio/datasets.py"
  - "scanpath_studio/dataio/corpora.py"
  - "scanpath_studio/dataio/corpus_spec.py"
  - "scanpath_studio/dataio/potec.py"
  - "scanpath_studio/dataio/onestop.py"
  - "scanpath_studio/dataio/meco.py"
  - "scanpath_studio/dataio/eyelink.py"
  - "scanpath_studio/figures/export.py"
  - "scanpath_studio/analysis/aggregation.py"
  - "scanpath_studio/ui/tour.py"
  - "scanpath_studio/ui/publication_ui.py"
  - "scanpath_studio/dataio/data.py"
  - "scanpath_studio/ui/trial_picker.py"
  - "scanpath_studio/dataio/readings.py"
  - "scanpath_studio/ui/controls.py"
  - "scanpath_studio/ui/trial_filters_ui.py"
  - "scanpath_studio/ui/corpus_overview.py"
  - "scanpath_studio/ui/wizard.py"
  - "scanpath_studio/ui/uploads.py"
  - "scanpath_studio/ui/mapping_ui.py"
  - "scanpath_studio/ui/data_source.py"
---

# Loading and performance

- **A new slow step gets a `loading.card`, not `st.spinner`**, with
  `progress.report()` from inside its loop. Under a *gated* card it reports at
  the start of its work on a miss, or the card shows late or never. Never create
  a Streamlit element inside a cached function.
- **Keep the plot stage's order**: notes before the figure go to
  `plot_notes_slot`, never into `tour_grp_plot` ahead of the figure.

The checklist form of these rules — the diff that triggers each, the check, and
the bug behind it — is in [`REVIEW.md`](../../REVIEW.md).
