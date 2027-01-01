---
description: "Python API and figure options: load eye-tracking data, plot and save figures, with defaults and matching CLI flags."
---

# Python API

The public API follows one pipeline:

```text
load data → list trials → plot → save
```

```python
import scanpath_studio as sps

words, fixations = sps.load_scanpath_data("ia.csv", "fixations.csv")
fig = sps.plot_scanpath(words, fixations, participant="p1", trial="t3")
sps.save_figure(fig, "scanpath.html")
```

Every function on this page is importable from `scanpath_studio`. The figure
builders also take the [figure options](#figure-options) as keywords.

## At a glance

```python exec="true"
from docs_support import api_index

print(api_index())
```

## Column names

The API preserves the column names from your files. For example, the bundled
demo's Words table uses `IA_ID` for word IDs and `IA_DWELL_TIME` for total
fixation duration. Use those names when selecting columns in functions and
figure options. Columns created by Scanpath Studio use its internal names.

Pass `names="canonical"` to `load_scanpath_data` to use the same internal names
across datasets. The example below shows the names returned for the sample data:

```python exec="true" source="above" result="text" session="api"
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
print(sps.list_trials(words, fixations).head(3))

columns = ["IA_ID", "IA_LABEL", "IA_FIRST_FIXATION_DURATION", "IA_DWELL_TIME"]
print(words[columns].head(3))
```

## Load your data

::: scanpath_studio.api.load_scanpath_data

::: scanpath_studio.api.ScanpathData

::: scanpath_studio.api.propose_schema

::: scanpath_studio.api.attach_stimulus_images

::: scanpath_studio.api.load_raw_gaze

::: scanpath_studio.api.choose_eye

::: scanpath_studio.api.load_participant_metadata

::: scanpath_studio.api.load_trial_metadata

::: scanpath_studio.api.load_text_metadata

## Load the sample data and public datasets { #load-the-sample-data-and-public-datasets }

::: scanpath_studio.api.load_sample_data

::: scanpath_studio.api.load_sample_raw_gaze

::: scanpath_studio.dataio.datasets.download_sample_data

::: scanpath_studio.dataio.potec.load_potec

::: scanpath_studio.dataio.onestop.load_onestop

::: scanpath_studio.dataio.meco.load_meco

## Draw a scanpath

::: scanpath_studio.api.build_authored_scanpath

::: scanpath_studio.api.load_authored_scanpath

::: scanpath_studio.api.sample_reading_draft

## Inspect

::: scanpath_studio.api.list_trials

::: scanpath_studio.api.list_screens

::: scanpath_studio.api.list_texts

::: scanpath_studio.api.run_analysis_recipe

::: scanpath_studio.api.combine_datasets

## Plot

::: scanpath_studio.api.figure_from_settings

::: scanpath_studio.api.plot_scanpath

::: scanpath_studio.api.animate_scanpath

::: scanpath_studio.api.compare_scanpaths

::: scanpath_studio.api.CompareScanpath

::: scanpath_studio.api.render_trial_screens

::: scanpath_studio.api.plot_corpus_figure

::: scanpath_studio.api.plot_analysis_recipe

## Figure options

Set layers, colors, sizes and legends with keyword arguments to `plot_scanpath`,
`animate_scanpath` or `compare_scanpaths`. The tables below list each option's
default and matching CLI `render` flag, under the section names of the app's
:material/tune: **Plot controls**. If an option applies to fewer than four views,
its row names them, and the first table gathers those options by view.
**Single plot** and **Single replay** show one scanpath.
**Compare** shows two scanpaths together or in separate panels, and
**Compare + Replay** replays two scanpaths.

For options with a fixed set of values, case, spaces, `-` and `_` are ignored;
other values raise a `ValueError`. A `--no-…` flag turns off an option that is
on by default.

`figure_options()` returns the keywords a builder accepts and their defaults.
`figure_options(choices=True)` also gives each option's accepted values, kind of
value, bounds, `render` flags and description.

::: scanpath_studio.api.figure_options

```python exec="true" idprefix=""
from docs_support import figure_options_reference, option_views_reference

print(option_views_reference(heading="###"))
print(figure_options_reference(heading="###"))
```

## Reproduce a figure in code

The app's :material/share: **Share** tab → **Code** shows the Python or CLI
code that rebuilds the figure on screen. Paste it into a notebook or a terminal
to get the same figure. `figure_code` writes the same code without the app, and
`render --print-code` prints it for a `render` command you already have.
**Open it in the app**, on the same tab, shows the
[`app_link`][scanpath_studio.api.app_link] call for the same view as **Share** →
**Link**. The call keeps the reading and figure options editable. Its
`link_params` dictionary carries additional settings such as the compared
readings, their screens and the title pattern.

```python exec="true" source="above" result="python" session="api"
print(
    sps.figure_code(
        participant="l7_183",
        trial="l7_183_2_1_1_Ele",
        show_heatmap=True,
        color_by="duration_ms",
    )
)
```

::: scanpath_studio.api.figure_code

For the code that exports many figures at once, see
[Export bundles](#export-bundles).

## Save

::: scanpath_studio.api.save_figure

### Publication figures

Pass the Plotly figure you want to prepare. A `.json` file reopens in the app and an `.html` file opens an offline editor. Other supported extensions render the artwork.

```python
recipe = sps.publication_figure(
    scanpath,
    name="Figure 2",
)
sps.save_publication(recipe, "figure-2.json")
sps.save_publication(recipe, "figure-2.svg")
```

::: scanpath_studio.api.publication_figure

::: scanpath_studio.api.save_publication

::: scanpath_studio.api.save_panel_proof

::: scanpath_studio.api.save_figure_layers

### Export bundles

`export_bundle` writes many trials' figures, replay videos and tables into one ZIP: the
bundle the app's :material/file_export: **Export** → **Export bundle** builds.
An `ExportOptions` holds the panel's choices, and its `scope` the trials, as
`AllTrials`, `OneTrial`, `SomeTrials`, `OneParticipant` or `OneText`. Its `dataset_name`,
spelled as the app's dataset list spells a public corpus, puts that corpus'
citation in the bundle's `README.md` and `CITATION.bib`.

```python
words, fixations = sps.load_sample_data()
sps.export_bundle(
    words,
    fixations,
    "bundle.zip",
    options=sps.ExportOptions(
        include_png=False,
        include_html=True,
        include_fixations=True,
        scope=sps.OneParticipant("l7_183"),
        dataset_name="Sample data",
    ),
)
```

For a video of each trial's replay, set `include_mp4` or `include_gif`. The playback
options of [`animate_scanpath`][scanpath_studio.api.animate_scanpath], such as
`playback_speed` and `trail_fixations`, then apply to the videos:

```python
sps.export_bundle(
    words,
    fixations,
    "videos.zip",
    options=sps.ExportOptions(
        include_png=False,
        include_svg=False,
        include_mp4=True,
        video_frame_cap=250,
        scope=sps.OneParticipant("l7_183"),
        screens=("Paragraph",),
    ),
    playback_speed=2,
)
```

The app writes this code for you: set the figure and the bundle there, then copy
**Code for this bundle** from the Export bundle panel. `bundle_code` writes the
same code without the app, and `scanpath-studio export --print-code` prints it
for an `export` command you already have.

```python exec="true" source="above" result="python" session="api"
print(
    sps.bundle_code(
        options=sps.ExportOptions(
            include_fixations=True,
            scope=sps.OneParticipant("l7_183"),
            screens=("Paragraph",),
        ),
        show_heatmap=True,
    )
)
```

::: scanpath_studio.api.export_bundle

::: scanpath_studio.api.bundle_code

::: scanpath_studio.figures.export.ExportOptions
    options:
      members: false

::: scanpath_studio.figures.export.AllTrials

::: scanpath_studio.figures.export.OneTrial

::: scanpath_studio.figures.export.SomeTrials

::: scanpath_studio.figures.export.OneParticipant

::: scanpath_studio.figures.export.OneText

## Recovery cache

A local app keeps the datasets you add, so they are there the next time it
starts. `add_dataset` adds one from a script: prepare the tables in Python, add
them, then run `scanpath-studio` and the app opens on them. `app_link` writes
a link that opens the app on one of them, at a reading, with the figure you
describe in `plot_scanpath`'s options. `remove_dataset` takes one off the list
again.

```python
sps.add_dataset(
    "Pilot 3",
    words="pilot3/ia_report.csv",
    fixations="pilot3/fixation_report.csv",
    canvas_size=(1920, 1080),
)
url = sps.app_link("Pilot 3", "p07", "t12", show_heatmap=True)
pair = sps.app_link("Pilot 3", "p07", "t12", link_params={"compare": "p08:t12"})
```

::: scanpath_studio.api.add_dataset

::: scanpath_studio.api.app_link

::: scanpath_studio.api.remove_dataset

A dataset's annotations can be read and written too, on a dataset you added and
on a built-in or public one such as `"Sample data"`: stars, tags and notes on
its trials, and flags and tags on its fixations and words. `write_annotations`
tags what a script finds, so reviewers find it in the app, and
`read_annotations` gives back what they marked, one table for each of the three.

```python
flags = pd.DataFrame({"participant_id": ["p01"], "trial_id": ["3"], "tags": "Review"})
sps.write_annotations("Pilot 3", flags)
sps.read_annotations("Pilot 3")
sps.read_annotations("Pilot 3", "fixations")  # or "words"
```

::: scanpath_studio.api.read_annotations

::: scanpath_studio.api.write_annotations

::: scanpath_studio.api.add_annotations

::: scanpath_studio.api.AnnotationsWriteResult

::: scanpath_studio.api.cache_status

::: scanpath_studio.api.clear_cache

## Version and updates

::: scanpath_studio.api.version_info

::: scanpath_studio.api.check_for_updates

## Citation

::: scanpath_studio.api.cite

## See also

- [Export and share](guides/exporting/index.md): the
  [batch pattern](guides/exporting/index.md#batch-pattern) for many trials, and
  [GIF/MP4 replays](guides/exporting/index.md#replays-as-gif-or-mp4).
- [CLI reference](cli.md): the same figures from the command line.
