# AGENTS.md — Scanpath Studio

A map of the codebase for AI coding agents (Claude, Copilot, Codex, …) and for
the people working alongside them: the modules, the data pipeline, the
conventions, and the gotchas that are not obvious from reading one file.
Workflow rules (commits, changelog, tracking work) are in [`CLAUDE.md`](CLAUDE.md);
contributor setup is in [`CONTRIBUTING.md`](CONTRIBUTING.md).

## Project

Interactive Streamlit workbench for **eye-tracking-while-reading** scanpath
visualization, for reading-research and NLP audiences. It ships as the PyPI
package `scanpath-studio`, as standalone desktop bundles (`desktop/`), and as a
hosted demo on Streamlit Community Cloud (`streamlit_app.py` at the repo root).

Demo corpus: 36 trials by 4 participants, two for each of 3 articles, at both
difficulty levels ({Adv, Ele}), from **OneStop Eye
Movements** (Berzak, Malmaud, Shubi, Meiri, Lion, Levy, *Scientific Data* 2025;
[doi:10.1038/s41597-025-06272-2](https://doi.org/10.1038/s41597-025-06272-2)),
kept under `scanpath_studio/sample_data/` as CSV and Parquet. Linguistic
features (`gpt2_surprisal`, `wordfreq_frequency`, `subtlex_frequency`,
`universal_pos`, `ptb_pos`, `dependency_relation`, …) are preserved. The
repository holds it (the tests, the docs build and the hosted app read it
there); the wheel and the desktop bundles do not: an installed copy downloads
it on first use, as one archive pinned by its size and SHA-256 (`sample_store.py`,
`datasets.download_sample_data`). Users see it as **Sample data**
(`constants.SAMPLE_DATA_NAME`); its token, `DEMO_CHOICE` (`"Bundled demo"`),
keys annotation stores, saved sessions and `?source=demo` links. A name read
back from a user's file goes through `constants.builtin_source` (or
`builtin_token`, which keeps a name that is no built-in's), which takes either,
unless one of the user's own datasets is listed under it (saved before the name
was reserved): then the name means theirs. The app's own token is compared
exactly (`corpora.citation_key`), never through it.

## Architecture

Every entry script — `streamlit_app.py` (Cloud, tests) and
`scanpath_studio/streamlit_entry.py` (what `scanpath-studio run` and the desktop
app launch) — calls `crash_report.run_app`, which imports and runs `app.main`
inside `crash_report.guarded`, so an uncaught error shows a "this is a bug —
report it" note above the traceback. Every `@st.dialog` / `@st.fragment` also
carries `@guarded()`, since Streamlit calls one directly when it reruns on its
own (a test enforces it).

The code is sorted into folders, listed here from the app down. Imports go
down when a module loads: `shared` from no other folder, `dataio` from `shared`,
`analysis` and `figures` from those before them, and `ui`, `api.py` and `cli.py`
from any (`tests/test_architecture.py` lists the exceptions, and the list only
shrinks). Some functions still import upward when they run.
A module's name is unique across folders, so the text below and the rules in
`.claude/rules/` write `plots.make_scanpath_figure` without its folder. Data and
assets (`sample_data/`, `assets/`, `publication_assets/`) stay beside the
folders.

```text
scanpath_studio/
├─ ui/                 the Streamlit app
│  ├─ comprehension.py  the structured questions in a stimulus table, parsed without the UI
│  ├─ app.py             entry point: page config, data preparation (`prepare_data`),
│  │                     trial filters, view dispatch, and the 🗂️ Data Management page
│  │                     (Current dataset and its editor, Dataset library)
│  ├─ dataset_registry.py the datasets on offer: the public-corpus registry and its loaders, each dataset's
│  │                     picker name and *About* text, file status, downloads and the local-folder switch
│  ├─ dataset_setup.py   which screen and recording setup a dataset uses (its own record, a saved
│  │                     override, the source's declared monitor, a data estimate) and the session keys it sets
│  ├─ menu.py            the header: Streamlit's `st.navigation(position="top")` with three views
│  │                     (🗺️ Scanpath · 📊 Corpus Analysis · 🗂️ Data Management) and ❓ Help's action
│  │                     entries, which arm a dialog and bounce back to the current view
│  ├─ ui_mode.py         the Scanpath view's Essentials | Full mode: how it is seeded (`?ui=`, cookie),
│  │                     the header switch, the CSS that hides the other mode's containers, ＋ More lists
│  ├─ tabs.py            the Scanpath view's panels: the plot, the rail and the subtabs
│  ├─ comparisons_tab.py the Scanpath view's 🔬 Comparisons and 📐 Line assignment subtabs
│  ├─ corpus_tab.py      the 📊 Corpus Analysis page: its destinations, views, group definitions and table downloads
│  ├─ analysis_pool.py   the trial filters beyond the Scanpath View: Corpus Analysis' pool bar, the funnel's look, the scope lines
│  ├─ data_page.py       the Data page's panels on the current dataset: Overview, Tables, Data checks
│  ├─ dataset_editor.py  ✏️ Edit dataset: the column mapping, tables added or re-read, census, setup, Save
│  ├─ corpus_overview.py the Texts and Participants summary charts, selection and profile drill-down
│  ├─ corpus_characteristics.py Texts → Text characteristics: number of words and mean word features by text
│  ├─ corpus_navigation.py the Corpus Analysis destinations and published summary/profile bookmarks
│  ├─ corpus_code_ui.py  Code for this chart, with both scripts and their input table
│  ├─ corpus_layout_ui.py the Corpus Analysis "Chart layout" popover and the figure entry it records in a recipe
│  ├─ corpus_datasets.py Groups' *Compare with datasets*: the other datasets stacked into the groups' pool
│  ├─ data_panel.py      the data panel left of the Scanpath plot: the trial's Fixations / AOIs tables,
│  │                     linked both ways to the figure by a view-only overlay component
│  ├─ context_menu.py    the shared right-click menu (preset tiles, My presets; the figure's comes via data_panel)
│  ├─ controls.py        the Scanpath rail
│  ├─ trial_filters_ui.py the trial-filter panel (`render_trial_filters`, `render_narrow_by`) and the
│  │                     summary chips; read back by every view as a `TrialFilters`
│  ├─ rail_form.py       the rail's `label | field` grid (`Form`, `current_form`, `popover_rows`) and
│  │                     `drop_stale`, shared by the rail, the trial filters and the tabs
│  ├─ mapping_ui.py      the column-mapping form (`column_mapping_ui`), its field specs and row tints
│  ├─ metadata_editor.py the participant, trial and text metadata controls shared by the wizard and Data Management
│  ├─ upload_ui.py       shared file-read error messages for the upload controls
│  ├─ uploads.py         reading an uploaded table once per file and read plan (`read_uploaded_frame`),
│  │                     and normalizing a mapped (words, fixations) pair (`normalize_pair`)
│  ├─ fields.py          the `label | field` row primitive shared by the rail, the wizard and the subtabs
│  ├─ wizard.py          the ➕ Add-dataset wizard (and dataset naming, rename, removal)
│  ├─ table_options_ui.py *File format*, *Missing-value codes* and *Remove repeated rows*, for Add and Edit
│  ├─ wizard_shell.py    the wizard's part registry (`STEPS`) and ✏️ Edit dataset's (`EDITOR_STEPS`)
│  ├─ dataset_table.py   the pure row model behind 📂 Available datasets
│  ├─ empty_start.py     the desktop's first visit with no dataset open: `opens_empty()` and the "Open your recordings" panel
│  ├─ original_screen.py the sample data's Answers and QA screens on their original image
│  ├─ url_state.py       deep links, 🔗 Share (Link · Code · File), settings-file save/restore + migrations
│  ├─ tour.py            sample invitation, task guides and the optional import walkthrough
│  ├─ feedback.py        offline troubleshooting, GitHub support links and bug-report details
│  ├─ loading.py         loading cards (revealed by a timer thread) with Cancel
│  ├─ dialogs.py         the one armed dialog (`OpenDialog`): `arm` / `armed` / `close`; a displaced post-load check waits for `start_run`
│  ├─ styles.py          the Streamlit theme (`APP_THEME`) and the injected CSS
│  ├─ html_embed.py      same-origin HTML iframes; plotly.js served from the app's own server
│  ├─ debug_log.py       in-app log + state inspector (❓ Help → About & citation → App details → Debug)
│  ├─ crash_report.py    the "report this bug" note around every run
│  ├─ trial_picker.py    the trial picker: its options, selection and sort keys, and Compare's options
│  ├─ plot_navigation.py the rail's *Find a setting…*: which plot editor owns a setting
│  ├─ widget_model.py    binds short-lived plot and trial-filter controls to the settings shared with history, files and links
│  ├─ viz_history.py     session-local undo and redo of plot edits
│  ├─ page_scripts.py    the browser-only listeners (keyboard shortcuts, the trial-change card, tooltip
│  │                     fixes, …) in `assets/page_scripts/*.js`, installed into the page once per load
│  ├─ wizard_watch.py    the wizard's browser guards: the lost-connection notice and the leave prompt
│  ├─ easter_egg.py      the About heading's triple-click easter egg
│  ├─ annotations_ui.py  the per-trial annotation editor and Data → Annotations
│  ├─ selection_ui.py    Export's and Share's *Include the selection*
│  ├─ item_annotations_ui.py  the dialog that flags and tags single fixations and words
│  ├─ data_source.py     typed dataset sources shared by the main view and Compare; comparison readiness, loading and per-dataset stimulus images
│  ├─ export_ui.py       the Current figure and Export bundle panels, scope, preview and download controls
│  ├─ publication_ui.py, panel_proof_ui.py
│  │                     the controls of `publication.py` and `panel_proof.py`
│  ├─ phrases_ui.py      the phrase underlines' controls
│  ├─ authoring_component.py, drawing_trials.py
│  │                     the drawing canvas and its tables (in `assets/authoring/*.js`), and the
│  │                     editor's per-trial history, details and navigation
│  └─ cite_button.py     the Cite popover under every figure, replay and bundle download
├─ dataio/             loading, mapping, public datasets, metadata, annotations
│  ├─ dataset_overview.py Streamlit-free: what the Data page summarises (Statistics counts and spreads,
│  │                     the screen catalogue, the Participants / Trials / Texts tables from the recordings)
│  ├─ trial_filters.py   the trial filters a pool is narrowed by (`TrialFilters`): one `Filter` per
│  │                     constraint, with a shared selection step (`narrow_pool`) for the main reading and Compare
│  ├─ readings.py        Streamlit-free: one reading sliced out of a frame (`extract_trial`), reading keys,
│  │                     the picker and bundle's shared trial list, labels, statistics and cross-dataset comparison frames
│  ├─ mapping_document.py shared column mapping records for Add, Edit and setup files
│  ├─ data.py            schema inference, normalization, filtering, the stimulus join, fingerprints
│  ├─ data_fields.py     `TableKind`, and each column-mapping field and reading measure described once:
│  │                     its label, auto-detection candidates, help, what blocks a mapping without it
│  ├─ column_names.py    the dataset's own column names behind the canonical ones
│  ├─ source_tables.py   the copy of the files a dataset was added from, which ✏️ Edit dataset
│  │                     reads again, and the one conversion (normalize + harmonize) Add and Edit run
│  ├─ text_files.py      how a text table is written (encoding, separator, a row of names or not), and
│  │                     rewriting one the readers would misread
│  ├─ r_files.py         an R data file's tables as the readers take them: which one a read is for, and
│  │                     the last files' tables kept so one import parses a file once
│  ├─ rda.py             the R serialization reader behind it, in place of AGPL pyreadr
│  ├─ table_cleaning.py  missing-value codes and repeated rows: finding them, and cleaning a table
│  ├─ derive_rules.py    *Extract IDs from file names or columns* as code writes it: the `derive=` / `--derive`
│  │                     rules, read into the import screen's own lines and applied the same way
│  ├─ setup_file.py      the import screen's *Download setup file*, read for `setup_file=` /
│  │                     `--setup-file`: mapping, derive lines, kept fields, merge, screen
│  ├─ multipart.py       trials recorded over several screens
│  ├─ metadata.py        participant / trial / text metadata tables (never broadcast onto frames)
│  ├─ annotations.py     stars / tags / notes, one store per dataset
│  ├─ selection.py       naming the fixations and words picked by hand, and listing them on a link or command line
│  ├─ item_annotations.py     the flag and tags on one fixation or word: matching, tables
│  ├─ annotation_highlights.py  the highlights that read them, for the open dataset
│  ├─ phrases.py         session-local phrase underlines for matching passages
│  ├─ dataset_store.py   the per-dataset swap the metadata tables and the annotations share
│  ├─ corpora.py         the public corpora on offer (`CORPORA`) and the lookups every surface reads:
│  │                     names, link tokens, citations. A new corpus is one module and one line here
│  ├─ corpus_spec.py     what a corpus says about itself (`PublicCorpus`), and how its loader is found
│  ├─ potec.py, onestop.py, meco.py  one public corpus each: its loader and its `PublicCorpus`
│  ├─ datasets.py        checked downloads, the sample data's among them; the experimental MultiplEYE
│  │                     reader
│  ├─ sample_store.py    where the sample data is (the package folder, else the per-user download),
│  │                     the archive it downloads from (URL, SHA-256) and its reproducible build
│  ├─ eyelink.py         the experimental EyeLink EDF import: the `edf2asc` wrapper (found, never
│  │                     bundled), ASC reading, trials / screens from `.vcl` draw lists and `.ias`
│  │                     interest areas, composed stimulus images, the resumable study folder and
│  │                     `load_eyelink`
│  ├─ dataset_identity.py
│  │                     local dataset ownership, portable references for uploads, `unique_name`
│  ├─ dataset_credit.py  a lab's optional dataset credit, shared by the dataset editor and exports
│  ├─ study_checks.py    a lab's planned readings and file mappings checked against the recordings
│  ├─ cohort_audit.py    the evidence behind a cohort profile; two revisions of a study compared
│  ├─ fixation_source.py one fixation traced back to the input cells it was drawn from
│  ├─ experimental_setup.py
│  │                     display-geometry conversions + `SetupSnapshot` with per-group provenance
│  ├─ persistence.py     the on-device recovery cache (loopback / desktop only)
│  ├─ data_health.py     the Data page's *Data checks* (experimental)
│  ├─ synthetic.py       the hand-built ground-truth trial and the example import pair
│  ├─ update_sample_data.py, onestop_shard.py
│  │                     maintainer scripts: regenerate the bundled demo; shard full OneStop
│  └─ caller_frames.py   table inputs for the API and recipes, normalized checks, the dataset's own column
│                        names in and out and the reading a call names (`resolve_trial`, `select_part`)
├─ analysis/           measures and corpus-level analysis
│  ├─ measures.py        reading measures, fixation→word assignment, word-box geometry accessors
│  ├─ aggregation.py     pure corpus-level aggregation for Corpus Analysis
│  ├─ analysis_recipe.py the JSON recipe downloaded beside each Corpus Analysis table
│  ├─ computations.py    the register of every computation shown to users (formula, units, precedence)
│  ├─ preprocessing.py   soft exclusion / merge pipeline and derived tables (experimental)
│  ├─ alignment.py       line assignment: a port of Carr et al.'s algorithms (experimental)
│  ├─ similarity.py      scanpath similarity (NLD) for Comparisons (experimental)
│  ├─ model_scanpaths.py synthetic scanpaths over a text; `ordered_word_rows` is used by alignment
│  └─ illustration.py    which views must carry the automatic *Illustration* label
├─ figures/            figures, replays, their settings and export
│  ├─ presets.py         stock views, palettes and the saved-design file used by the rail and recovery
│  ├─ link_defaults.py   the settings a Share link leaves out, by version (link_defaults.json), and how a link is shortened and filled in
│  ├─ settings_kinds.py  what each saved setting is (toggle, colour, choice, bounded number…): its link encoding, link reading, clamping, stored-value checks
│  ├─ view_links.py      the view request a script links to (`api.app_link`, `open`): figure keywords, dataset slugs and reading IDs → link params
│  ├─ plot_config.py     the settings-file serializer shared by Share and the export bundle
│  ├─ rail_settings.py   Streamlit-free: the rail's settings as the figure builders' keywords
│  │                     (`resolve_settings` and `build_figure_settings`), normalized for Share → Code
│  ├─ figure_mode.py     the four modes for drawing or replaying one or two readings
│  ├─ compared_readings.py scanpaths B, C and D as one typed value, and the settings file's one reader of them;
│  │                     `CompareScanpath`, the API's C or D
│  ├─ saved_view.py      draw a saved view against the dataset supplied to the CLI or Python
│  ├─ settings_document.py the saved view settings and their released file spellings
│  ├─ view_request.py    the reading, mode and figure settings shared by the app, API and CLI
│  ├─ figure_defaults.py each API builder's figure options at the app's default design (`figure_options`)
│  │                     and the `palette=` preset's expansion
│  ├─ figure_fields.py   `FigureSettings` (the render contract) and each field described once: its kind,
│  │                     bounds or choices, the views it changes, its flag; `parse` reads a value
│  ├─ figure_style.py    figure defaults: font, colours, scales, fixation and saccade styles, each
│  │                     design setting's bounds, `PLOTLY_CONFIG`, the palettes, the legend layout
│  ├─ plots.py           the Scanpath view's Plotly builders + layer split
│  ├─ axis_style.py      a chart's axis titles (beside or above the plot), tick step, suffix and range
│  ├─ overlay.py         checks for mismatched screens, texts and word boxes in shared plots and replays
│  ├─ corpus_code.py     a chart's arguments, Python and CLI snippets and Parquet table
│  ├─ corpus_figures.py  the Corpus Analysis figures, which `api.plot_corpus_figure` draws headless
│  ├─ corpus_style.py    Streamlit-free: `CorpusStyle`, a Corpus figure's saved layout (titles, ticks, ranges,
│  │                     legend, mark sizes), read from a recipe and applied to a drawn figure
│  ├─ code_snippet.py    the Python / CLI code that reproduces the figure on screen
│  ├─ bundle_snippet.py  the Python / CLI code that writes an export bundle
│  ├─ figure_output.py   what a figure file accepts: the output a path and its size options name
│  ├─ export.py          bulk export (figures, replay videos + tables, per trial or combined)
│  ├─ bulk_renderer.py   Kaleido page reuse and browser recycling for bulk figures
│  ├─ animation_export.py GIF / MP4 from the replay (warm Kaleido + Pillow / imageio-ffmpeg)
│  ├─ export_video.py    one reading's replay video in an export bundle
│  ├─ export_status.py   shared export stages and byte signatures
│  ├─ chart_axes.py      coordinates shared by fixation charts and their raw-gaze layer
│  ├─ replay_frames.py   a replay as completed traces plus each reading's fixation onsets
│  ├─ publication.py     portable publication figures (one renderer for app, offline editor, CLI)
│  ├─ panel_proof.py     a two-panel comparison at its physical print size, and its export
│  ├─ export_archive.py  disk-backed bulk downloads, served one ZIP piece per request
│  ├─ export_dictionary.py
│  │                     the types and units of the CSV columns an export bundle writes
│  ├─ export_formats.py  the figure, video and table formats a bundle writes, for panel, CLI and API
│  ├─ export_png.py      lossless compression of the browser-drawn PNGs for bulk export
│  ├─ export_retry.py    retries a bundle's failed figure and video files within the session
│  ├─ authoring.py       the editable path in one trial
│  ├─ authored_trials.py multi-trial drafts
│  └─ file_citation.py   writes the citation into each exported file's metadata, editing bytes in place
├─ shared/             helpers and constants every folder may import
│  ├─ link_names.py      released and former names of options and link params, and the session key each option's control is held under
│  ├─ session_keys.py    the session keys / URL params that are a wire format, as constants
│  ├─ progress.py        a Streamlit-free progress + cancel hook for loaders and builders
│  ├─ constants.py       column names, experimental-feature gates, upload limits, citation metadata,
│  │                     data-source identity, view labels, session and layout keys
│  ├─ icons.py           `ICONS`, the icon vocabulary, and the label helpers `icon_html`,
│  │                     `md_literal` and `spoken`
│  ├─ js_assets.py       reads the JavaScript shipped under `assets/` (page scripts, the replay player)
│  │                     without its header comment
│  ├─ atomic_write.py    replace a file so readers see the old one or the new one, never part of one
│  ├─ file_lock.py       an advisory lock shared by processes publishing local files
│  ├─ keyword_check.py   the runtime check for options taken as `**options: Unpack[SomeTypedDict]`
│  ├─ documents.py       the versioned JSON files read back (settings, designs, drafts, recipes,
│  │                     snapshots, the cache and study manifests): `DocumentFormat`, `decode`
│  ├─ lazy_streamlit.py  `st.cache_data` / `st.cache_resource` / `st.session_state`, Streamlit imported on first use, so `data` and its dependents import without it
│  ├─ citation.py        the citation in every format (BibTeX, APA, RIS, CSL-JSON, a figure credit),
│  │                     and what a public corpus' citation holds (each is in its module)
│  ├─ build_info.py      which build this is (release, git checkout, desktop stamp, VCS install)
│  └─ updates.py         *Check for updates* against the latest GitHub release (on request only)
├─ api.py             the public Python API (`load_scanpath_data`, `plot_scanpath`, `animate_scanpath`,
│                     `compare_scanpaths`, `save_figure`, `figure_code`, …)
├─ cli.py             `scanpath-studio`: `run`, `render`, `corpus`, `add`, `remove`, `open`, `cache`,
│                     `version`, and the experimental `analyze` and `check`
├─ __init__.py        `__release__`, the lazy `__version__`, and lazy re-exports of `api.py`
└─ __main__.py, streamlit_entry.py
                      `python -m scanpath_studio` → the CLI; the script `run` hands to `streamlit run`
```

`sample_data/` holds the bundled demo (its OneStop subset in the repository only, downloaded
on first use elsewhere; `scripts/build_sample_data_archive.py` builds the archive); `desktop/` the PyInstaller launcher, spec
and smoke tests, `bundle_licenses.py`, which gathers the bundled libraries' license texts, and `desktop_update.py`, the desktop app's own *Update &
restart*, which only the bundle ships, so the app imports it inside a `try`;
`paper/` the scripts that make the manuscript's figures;
`scripts/` docs, release and recording helpers, `eyegenbench_to_studio.py`, which adds EyeGenBench corpora and model runs as datasets (`api.add_dataset`), and `dundee_to_studio.py`, which turns a user's own copy of the Dundee corpus into a words table, a fixations table and a setup file (it may not be redistributed, so the app never downloads it).

### Pipeline

```text
uploaded/sample table(s) → infer_*_schema → normalize → canonical columns
                       → select_trials / filter_trials → build_combo_options → view renderers
                       → make_*_figure / export / Corpus Analysis aggregations
```

### Canonical columns

After `data.normalize`:

- **Words**: `participant_id`, `trial_id`, `text_id` (`unique_*` variants kept
  when present), `word_id`, `text`, `line_idx`, `x`, `y`, `width`, `height`.
  Plus EyeLink IA columns (`IA_*` renamed to `first_fixation_duration_ms`, etc.) and
  linguistic features when shipped.
- **Multipart words** additionally carry `screen_id`, positive 1-based
  `screen_index`, and optional per-screen `canvas_width` / `canvas_height`.
  `combined_screen` (words, fixations and raw gaze) marks a screen that shows
  other screens of its trial again; `multipart.counted_once` drops it.
- **Fixations**: `participant_id`, `trial_id`, `text_id`, `x`, `y`,
  `duration_ms`, `timestamp_ms`, `fixation_id` (synthesized per trial when
  absent), `word_id`, `pass_index`, `saccade_type`, `saccade_amplitude`
  (pixels), `eye`, `order_in_trial`, and — when the export carries EyeLink's
  degree-valued amplitudes — `next_saccade_amplitude_deg` /
  `prev_saccade_amplitude_deg`, kept distinct from the pixel amplitude.
- **Multipart fixations** keep those parent-global clock/index columns and add
  `screen_id`, `screen_index`, optional `screen_timestamp_ms`,
  `screen_fixation_id`, and per-screen canvas metadata. Scientific grouping
  uses `(participant_id, trial_id, screen_id)`; coordinate spaces are never
  connected across screens.
- **Text Word IDs.** A Word/IA ID column without any numeric key
  (`w1`, `Hello_3`) is read as keys (`data.read_word_ids`): the text goes to
  `word_key` (`constants.WORD_KEY`, shown and exported under the column's own
  name), and `word_id` stays numeric for every consumer — on the words, each
  key's position in its text (and screen), 1, 2, … in the row order of the
  reading that lists the most of the text's keys, one number for every reader
  (`data._number_word_keys`); on the fixations, the number of the word with
  exactly that key in the same trial (`data.match_text_word_ids`, in
  `harmonize_frames`). Automatic order treats a column containing any
  numbers as numeric and leaves nonnumeric cells blank. With **Word order**
  set to **Row order** or an explicit position column, the IDs are exact keys
  and the numeric positions follow the selected order.
- `data.INTERNAL_COLUMNS` (`_aoi_trial_id`, `_base_trial_id`,
  `_stimulus_words`, …) stay in the frames and the recovery cache and are
  dropped by `data.drop_internal_columns` wherever data leaves the app (export,
  `analyze`, the Data page's tables, the editor's field options).

### Reading measures

`measures.py` computes, per (participant, trial, word): `first_fixation_duration_ms`
(FFD), `first_pass_gaze_duration_ms` (FPRT), `regression_path_duration_ms`
(RPD / go-past), `total_fixation_duration_ms` (TFD), `n_fixations`,
`first_pass_skip_flag` (first pass), `total_skip_flag` (never fixated),
`regression_in_flag`, `regression_out_flag`, `first_fix_x/y`, plus
landing position/distance, regression-in count, second-pass duration and
single-fixation duration. Every definition follows EyeLink's `IA_*` meaning;
pre-computed IA values on the words table win column by column over computed
ones. Fixations are enriched with `saccade_amplitude`, `progression`,
`is_regression`, incoming/outgoing angles, and run/pass columns.

**Word summaries use the measures the dataset brought**, mapped as
optional Words-table fields (`data_fields.BROUGHT_MEASURES`, schema keys
`measure_*`, auto-detected from EyeLink `IA_*` names). Without one, Corpus
Analysis offers participant charts from recorded fixation durations and,
where available, incoming saccades. The measures the app computes itself are off by
default — see *Experimental features*. `total_skip_flag` is not a field of its
own: `data.normalize` derives it from the fixation count the dataset brought,
or else its total fixation duration (`measures.never_fixated`).

### Areas of interest (AOIs)

AOIs are **not computed** — they are the data's own word bounding boxes, given
as `(x, y, width, height)` or EyeLink's `(IA_LEFT, IA_RIGHT, IA_TOP, IA_BOTTOM)`
(converted by `data.normalize`), and used **exactly as given**:
`measures.word_box_bounds` is the one accessor and returns `x .. x + width`
unmodified. On a tiling corpus such as the OneStop demo each box carries the
space after its word, and a fixation there belongs to that word, as in EyeLink's
report. Every containment test goes through `measures.word_box_contains`, which
is half-open (`x0 <= x < x1`), so a point on an edge two boxes share belongs to
the box that starts there. Positions *inside* a word go through
`word_char_advance` / `word_glyph_span`.

The **fixation→word assignment** is the data's own when the fixation table maps
a Word ID — used exactly as given, a blank staying blank; a text Word ID is
looked up by its exact text in its trial's words, and a text ID is never
matched to a number, nor a number to a text ID. Only when it has
none does `measures.assign_fixations_to_words` derive it from geometry:
box containment, else `word_id = NaN` (no snapping to a nearby word). That
assignment feeds the reading measures. The "out-of-text" flag uses the recorded
coordinates and actual box containment, independently of the mapped Word ID
(`measures.fixation_in_text_mask`); "color by line" derives visual lines from
word-box `y` clustering (`measures.cluster_word_lines`) because `line_idx` is
often a constant in IA exports.

### Metadata tables

Optional **separate** tables — one row per participant, per trial, or per text
— attached on the 🗂️ Data page or headlessly (`api.load_participant_metadata`
and siblings, `render --participant-metadata`). Their columns behave like fields
in the data: trial filters (`filter_meta_*`, `filter_trialmeta_*`,
`filter_textmeta_*` keys), chips, sorting, Data Inspection, and `metadata/*` in
the export bundle. One implementation serves all three: a
`metadata.MetadataTable` carries its `metadata.Grain`, and everything that
differs by grain (its id candidates, session keys, loaded keys, join) hangs off
the grain, so a caller loops over `Grain` instead of keeping three copies.

**Never broadcast a metadata table onto the word/fixation frames.** A
participant-grain constraint becomes a set of reader ids for the existing
participant filter (`metadata.matching`), and the only join is
`metadata.joined_trials` onto the small per-trial `combos` frame in
`app._AppRun._trial_combos`.
Duplicate rows that *disagree* are dropped and reported, never resolved by
taking the first. The tables belong to a dataset: the session keys hold the
selected dataset's, and `metadata.activate_dataset` swaps them when the
selection changes.

### Annotations & trial filtering

`annotations.py` keeps stars / tags / notes keyed by
`(participant_id, trial_id)` (or with `screen_id`), and in the same entries the
flag and tags on single fixations and words, **one store per dataset**,
swapped by `annotations.activate_dataset` through the same
`dataset_store.DatasetStore` as the metadata tables. Import it as
`import scanpath_studio.dataio.annotations as …` — `from scanpath_studio import
annotations` binds the package's `from __future__ import annotations`
feature instead. Its widgets — the per-trial editor and 🗂️ Data → Annotations
(export, import review, delete) — are in `annotations_ui.py`, which reads and
writes the store only through `annotations.py`. The Export bundle can
carry the same `annotations.json`.

`item_annotations.py` holds what the fixation and word marks are: a fixation is
named by its `fixation_id` and eye, a word by its `word_key` or else `word_id`,
always on its screen, since a trial's IDs may restart on each screen. A mark
from a file that names no screen or eye is on every item it matches;
`place_marks` puts it on the exact ones. The menu and the data panel
(`data_panel.py`) edit them, with the dialog in `item_annotations_ui.py`.
A figure reads them from two columns of its tables, `annotation_flagged` and
`annotation_tags` (`item_annotations.annotated_table`), for the *Flagged* and
*Tagged* rules and word highlights: `annotation_highlights.py` joins them in the
app, `export.py` in a bundle, and `api.add_annotations` / `--annotations` in a
script. They are joined only while a highlight reads them, so annotating
rebuilds no other figure.

`trial_filters_ui.render_trial_filters` (read back via `trial_filters_ui.read_trial_filters` as a
`trial_filters.TrialFilters`) and `data.filter_trials` / `data.filter_to_keys`
narrow the trial pool by condition and annotation state before
`build_combo_options`. A condition is
decided **per reading** `(participant_id, trial_id)` from whichever table
carries its column and applied to every table, raw gaze included
(`data.select_trials` → `TrialSelection`); a reading two tables disagree on is
left out and reported, never decided for one table.

### Experimental features

Some finished-but-unvalidated or unfinished features are off unless
`SCANPATH_EXPERIMENTAL=1` is set (gates in `constants.py`, read at call time):

- drift correction / line assignment (`alignment.py`) and its 📐 Line
  assignment subtab;
- NLD similarity scoring in Comparisons (`similarity.py`);
- the preprocessing panel and the Data page's derived analysis tables
  (`preprocessing.py`);
- the reading measures the app computes itself (`computed_measures_enabled`):
  without the flag `api.compute_word_metrics` / `trial_summary` /
  `reader_summary` / `preprocess_data` / `analysis_tables` raise, `analyze` is
  refused, the export bundle offers no measure family, and Corpus Analysis drops
  the views computed from fixations; the computation register marks these
  entries `computations.EXPERIMENTAL_IDS`;
- Corpus Analysis's *Per sentence* subtab;
- the MultiplEYE session-set format (`multipleye_format_enabled`): the
  wizard's *Dataset format* choice, `datasets.load_multipleye` and
  `render --multipleye`. A dataset already added that way still opens;
- EyeLink EDF import (`eyelink_import_enabled`, the `edf` extra): `eyelink.py`'s
  entries, `api.import_eyelink` / `load_eyelink` / `add_eyelink_dataset`, the
  CLI's `import-eyelink` and `render --eyelink-study` raise without the flag.
  `edf2asc` comes from the user's EyeLink Developers Kit (`SCANPATH_EDF2ASC`,
  `PATH`, known install folders);
- the data checks (`data_checks_enabled`): the Data page's *Data checks* panel
  (recording quality checks, the comparison with planned trials, the
  affected-readings review) is not offered, `api.check_data_health` raises and
  the CLI's `check` is refused. The Scanpath view's notice when a check flags
  most of a table stays, without its link to the panel.

Hidden, not broken: the code and its tests stay, CLI flags still parse (they
are only hidden from `--help`), and the docs site does not describe them.

## Build / Lint / Test

```bash
# Run everything through uv: it resolves CI's toolchain (pandas 3, the ruff
# pinned in the `lint` extra). A bare `pytest` / `ruff` / `python` on PATH can
# be another interpreter with another pandas and an older ruff, and pass code
# CI rejects. (`pip install -e ".[test,lint]"` in a venv is the non-uv route.)

# Run the app — bind to loopback: the recovery cache and local folder access
# are off on a server other machines can reach, and a bare `streamlit run`
# listens on every interface.
uv run streamlit run streamlit_app.py --server.address 127.0.0.1
uv run scanpath-studio                       # binds 127.0.0.1 itself

# Tests
uv run --extra test pytest -n auto tests/test_measures.py  # the tests for what you changed
uv run --extra test pytest -n auto                   # the full suite (CI runs it on every PR)
uv run --extra test pytest --cov                     # coverage; floor in pyproject.toml
uv run --extra test python scripts/verify_change.py  # see a change work (/verify)

# Lint and type check — the `lint` extra, never `test`'s ruff
uv run --extra lint ruff check .
uv run --extra lint ruff format .
uv run --extra lint ty check

# Regenerate the bundled L1 demo from the OneStop Full per-part reports, the raw ASC
# files and the Experiment Builder project the readers ran (its DataViewer draw lists
# and runtime images give each screen's stimulus)
uv run python -m scanpath_studio.dataio.update_sample_data --source-dir /path/to/onestop-full --asc-dir /path/to/asc --experiment-dir /path/to/ose_2p_l1_l60_tower_st

# Standalone desktop bundle (needs `pip install . pyinstaller` — non-editable)
# Output: dist/ScanpathStudio.app on macOS, dist/ScanpathStudio/ elsewhere.
pyinstaller --clean --noconfirm desktop/scanpath_studio.spec
python desktop/smoke_test.py     # signature + selfcheck + server-boot smoke test

# Docs site (MkDocs Material; API autodoc via mkdocstrings from docstrings)
uv run --extra docs mkdocs serve           # local preview
uv run --extra docs mkdocs build --strict  # CI gate; don't add -q, it hides the warnings --strict fails on
sh scripts/refresh_docs_media.sh           # re-capture every screenshot, GIF and video of the app
```

User-facing docs live in `docs/` and publish to
<https://lacclab.github.io/scanpath-studio/>. The Python API reference is
generated from the `api.py` docstrings, so keep those current. The gallery,
printed example output, CLI and figure-option references, and the Cite page are
generated at build time by `exec="true"` fences calling
`scripts/docs_support.py` — see CONTRIBUTING.md → *Docs site*.

CI (GitHub Actions) runs, on every PR and every merge to `main`: the whole
suite once, on Python 3.12, split over four jobs (`Tests k/4`, by
`SCANPATH_TEST_SHARD` in `tests/conftest.py`), whose coverage the `Coverage`
job adds up and fails below `[tool.coverage.report] fail_under` in
`pyproject.toml`; ruff lint + format checks; `mkdocs build --strict`; a browser
smoke test; and a Windows export check. A PR that changes nothing but Markdown
outside the package and `.github/` runs only the tests that read Markdown, and
no coverage, browser or Windows job (the `Scope` job, `scripts/ci_scope.py`);
the merge to `main` runs everything. Every supported Python (3.11–3.15) runs
weekly, on each `v*` tag, and by hand (`gh workflow run ci.yml --ref <branch>`,
which `/release` does before tagging). The HTML coverage report and the README
badge are published with the docs site for each release tag.

## Code style

- `from __future__ import annotations` at the top of every Python file.
- snake_case functions/variables, PascalCase classes, UPPER_SNAKE_CASE
  constants. Files: snake_case.py.
- Sorted imports via ruff (`--select I`). stdlib → third-party → local.
- Use `pd.DataFrame` and `np.ndarray` as type hints directly.
- Add return type hints to public functions.
- Streamlit: `@st.cache_data` for expensive loaders, with every DataFrame
  parameter underscore-prefixed and identity passed as an explicit
  `data.frame_fingerprint(df)` key. Use `st.warning` (not `st.toast`) for
  per-rerender warnings.
- Plotting: y-axis inverted (`y_range = [max, min]`) for screen coordinates.
  Word boxes + the word-level heatmap use `layout.shapes`. Saccades are a SINGLE
  trace with `None` separators (never one trace per saccade).
- Centralized palette / sizing in `figure_style.py`. Marker sizes come from
  `plots.compute_marker_sizes` so single-trial and comparison figures render
  identically.
- Icons drawn as chrome (labels, `icon=`, headings, alerts) come from
  `icons.ICONS` — Material Symbols, keyed by concept; inside raw HTML use
  `icons.icon_html`. Never a literal emoji or `:material/…:` there
  (`tests/test_icons.py`). Prose — help text, tour bodies, docstrings, `cli.py`
  — keeps its emoji ("the 🗂️ **Data** page"). The docs site names an app icon
  with the label's own shortcode, `:material/database: **Data**`, which
  `scripts/mkdocs_hooks.py` draws in the font Streamlit ships.
- Comments describe the code as it is now — what it does and why. No issue
  numbers, dates or history; those belong in commits and PRs.

## Testing patterns

- `tests/conftest.py` exposes `sample_words_df`, `sample_raw_gaze_df`,
  `normalized_words_df`, `normalized_fixations_df`, `synthetic_words_df`,
  `synthetic_fixations_df`.
- `tests/synthetic_data.py` is a fully specified 6-word / 2-line trial with
  hand-traced `EXPECTED` values (incl. a regression and one out-of-text
  fixation); `tests/test_synthetic.py` asserts every measure and geometry
  helper exactly. It is shared with `scanpath_studio/dataio/synthetic.py`.
- `tests/test_smoke.py` exercises the full pipeline (load → infer → normalize
  → plot) against the bundled sample, including a check that saccades collapse
  to a single trace.
- `tests/test_apptest.py` and many more files boot the whole app headless with
  `streamlit.testing.v1.AppTest.from_file("streamlit_app.py")` and drive
  widgets — the preferred way to test app behavior. `tests/conftest.py` pins
  every `AppTest.from_file` to `?ui=full` (a test sets
  `at.query_params["ui"]` itself to open Essentials); an `AppTest.from_function`
  app seeds no mode, so `ui_mode.current_mode()` there is Essentials.
- Contract tests: `tests/test_session_key_contract.py` pins the wire-format
  keys, `tests/test_citation.py` the version parity, `tests/test_computations.py`
  the computation register against the code.

## Adding a new column convention

Add the name to the field's `candidates` in `data_fields.py` (the `Field`
entries of `FIELDS`, or a shared list such as `TRIAL_CANDIDATES`).
`pick_column` walks the list and picks the first existing column; the mapping
form, the API's error messages and `propose_schema` all read the same entry.
Optional passthrough columns (e.g. `saccade_amplitude`, IA measures) go through
the `WORD_OPTIONAL_FIELDS` / `FIX_OPTIONAL_FIELDS` tuple tables instead,
applied by `_apply_optional_fields` during normalization.

## Adding a new reading measure

1. Compute it per trial in `measures._trial_word_measures` (a walk-order
   measure in `measures._TrialWalk`), with its unfixated value in
   `measures._UNFIXATED_DEFAULTS` and its column in `measures._CANONICAL_NAMES`.
2. Add it to `WORD_OPTIONAL_FIELDS` in `data.py` if it can come pre-computed
   from EyeLink IA columns.
3. Add a `computations.py` register entry — its formula, unit, grouping keys,
   missing behaviour and precedence. A `MEASURES` entry with no register row
   fails `tests/test_computations.py`.
4. Surface it in `controls.color_field_options` (if useful for coloring) and
   register it in `data_fields.MEASURES` (surfaced via
   `aggregation.available_measures`, which feeds the measure pickers). A
   per-word measure a dataset can bring also goes in `BROUGHT_MEASURES`, with
   its `short` label, `name` and auto-detection `candidates`: that makes it an
   optional Words-table field on every surface.
5. Add a test under `tests/test_measures.py`.

A measure the app computes itself is experimental: without
`SCANPATH_EXPERIMENTAL` it is hidden from Corpus Analysis and the API refuses
it (see *Experimental features*).

## Adding a new figure type

1. Add a `make_*_figure` function in `plots.py` using the helpers
   `compute_axis_ranges`, `compute_marker_sizes`, `_saccade_segments`,
   `_add_word_labels` — or, for a Corpus Analysis chart over many
   readings, in `corpus_figures.py`.
2. Wire it into a view in `tabs.py`, or `corpus_tab.py` for Corpus
   Analysis (spatial figures through `tabs.render_true_scale_chart`, never
   `st.plotly_chart`). A Corpus Analysis view is one `CorpusView` entry in its
   tab's registry
   (`_TEXT_VIEWS`, `_READER_VIEWS`, `_GROUP_VIEWS`, `_GROUPS_VIEWS`), drawn
   from the tab's scope; never rename an entry, since sessions, recipes and
   the Overview's profile links carry its name.
3. Add a smoke test in `tests/test_smoke.py` that builds the figure against
   the bundled sample.

## Exposing a feature on every surface

Scanpath Studio has four parallel entry points. A user-facing feature (a new
toggle, option, or parameter) is only "done" when it reaches **all** of them:

1. **Visual UI** — the Streamlit control (`controls.py` widget + a `global_*` /
   `single_*` / `filter_*` session key, read by `_collect_viz_settings`).
2. **Deep link / Share** — the URL contract: the control's `Setting` in
   `settings_kinds.SETTINGS` (a figure option's comes from
   `figure_fields.FIELDS`; its kind decides how a link reads it, the range it
   is clamped to and how a stored value is checked), `apply_url_preset`
   (read) and the inverse `_build_share_query` (write) in `url_state.py`, and
   the settings file if it is a plot setting.
3. **CLI** — a `render` flag in `cli.py` (follow the per-layer `--no-*` pattern).
4. **Headless API** — a parameter on the relevant `api.py` builder
   (`plot_scanpath` / `animate_scanpath` / `compare_scanpaths`).
   `figure_defaults.CANONICAL_FIGURE_DEFAULTS` gives every figure option its builders'
   default; add an entry there only when the app opens on another, so
   headless output matches the app.

Every figure option is a field of `figure_fields.FigureSettings` with one
entry in `figure_fields.FIELDS`: its kind (`Number`, `Choice`, `Color`, …), its
bounds or choices and the views it changes. The API's accepted options, the
docs' option table, the value parsing and the Code snippet's view filter are
read from that entry, so a new option is declared there once.

Every figure option also needs a `render` flag and a `code_snippet` emitter.
For an option whose flag is spelled after it and whose value is one switch,
number, colour, choice, column, text or pair of numbers, both are generated
from its entry (`code_snippet.FIELD_FLAGS`): the flag's name from the field's,
its value name, choices, bounds and help from the entry (`help`, `metavar`,
`integer`), a switch's flag the one that changes its default. Give such an
entry its `help`. A blank colour, column or text value (`--name ''`) reaches
the builder as `''` unless the option is listed in `cli._NONE_WHEN_EMPTY` (it
means the option's `None`) or `cli._DEFAULT_WHEN_EMPTY` (it leaves the
default); such a value that needs a check beyond its field's (a Plotly colour
scale, a fill colour with RGB channels) gets its argparse `type` in
`cli._FLAG_TYPES`. Write a flag and emitter by hand (`cli.py`,
`code_snippet._EMITTERS_BY_HAND`) only for another spelling or a composite
value; give a hand-written flag that takes one number or one choice its
field's reader (`type=_field_type(name)`, or `_choice_type(name)` with
`choices=_cli_choices(name)`). `tests/test_render_every_option.py` sets each
option off its default and fails on one the Share → Code snippet cannot
reproduce, or whose command does not reach the builder.

What else fails when a surface is missed:
- `tests/test_saved_state_contract.py`: a key a link carries but the settings
  file or the recovery cache drops;
- `tests/test_widget_bounds.py`: a control's range differs from the link's
  clamp;
- `tests/test_url_garbage.py`: a menu value a link would drop;
- `tests/test_wire_golden.py`: a released link, settings file or cache, or a
  captured annotations file, designs file or recipe, that no longer restores,
  or an export bundle whose files or columns changed;
- `tests/test_parser_fuzz.py`: a reader of a link or a user's file that fails
  with anything but a `ValueError`;
- `tests/test_shape_matrix.py`: a data shape that misses a surface.

## Gotchas

The rules that are not obvious from reading one file live one file per area
in `.claude/rules/`, so Claude Code loads each only when it works on the files the
area covers (their `paths:` header). Read the one for the area you change:

- [State and the wire format](.claude/rules/state-and-wire-format.md) — widgets, session keys, deep links and settings files.
- [Data](.claude/rules/data.md) — loading, normalizing and joining the dataset's tables.
- [Figures](.claude/rules/figures.md) — building, embedding and exporting figures.
- [Loading and performance](.claude/rules/loading-and-performance.md) — slow steps, loading cards and the plot stage.
- [Compare](.claude/rules/compare.md) — Compare's second dataset (scanpath B).

[`REVIEW.md`](REVIEW.md) holds the checklist form — the diff that triggers each
rule, the check, and the bug it came from — and a test named in a rule fails
when it is broken.

## Which viz settings apply in which render path

The rail is one control set feeding three builders (static, Animate and
Compare; the co-animation is the Animate builder given a second reading). Which
of the four views each figure option changes — and so which controls
`controls._mode_gate` greys out — is its field's `views` in
`figure_fields.FIELDS`; the docs build generates the reference's view tables
from it. [`RENDER_PATHS.md`](RENDER_PATHS.md) maps the builders and notes how
each setting reaches them. Read it before adding or changing a figure option,
and update its notes in the same PR.

## Releasing

Run `/release`. Start each version in `CHANGELOG.md` with a short
`### Feature highlights` section, illustrated when the UI changes.
The release workflow rolls the `changelog.d/` fragments into `CHANGELOG.md`,
re-captures the app's media when the UI changed, bumps `__release__` in
`scanpath_studio/__init__.py` and `version` + `date-released` in `CITATION.cff`
together (`tests/test_citation.py` enforces parity), lands the bump through a
PR, and tags the merge commit `v<version>`, which publishes to PyPI and builds
the desktop bundles.
