---
description: "Python API and figure options: load eye-tracking data, plot and save figures, with defaults and matching CLI flags."
---

# Python API

This example lists the first few readings in **Sample data** and saves
one paragraph as an interactive HTML figure. The sample contains 36 trials
from four readers in OneStop Eye Movements. An installed copy downloads
the data on first use (about 13 MB).

```python
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
print(sps.list_trials(words, fixations).head())
fig = sps.plot_scanpath(
    words, fixations, participant="l7_183", trial="l7_183_2_1_1_Ele", screen="Paragraph"
)
sps.save_figure(fig, "scanpath.html")
```

Open `scanpath.html` in your browser. To use your own recordings, replace
`sps.load_sample_data()` with `sps.load_scanpath_data("ia.csv", "fixations.csv")`
and choose IDs from `sps.list_trials(words, fixations)`. For a trial with
several screens, use `sps.list_screens(words, fixations)` to find the screen
ID. Omit `screen` for a single-screen trial.

Import the functions on this page from `scanpath_studio`. Pass
[figure options](#figure-options) as keywords to the scanpath builders.

## At a glance

```python exec="true"
from docs_support import api_index

print(api_index())
```

## Column names

By default, the API keeps your original column names. For example, the
sample data uses `IA_ID` for word IDs and `IA_DWELL_TIME` for total fixation
duration. Use the names in the returned tables when you select columns or
set figure options. Columns the app creates use its standard names.

For consistent names across studies, pass `names="canonical"` to
`load_scanpath_data`. The example below uses the default names from the
sample files so you can see the EyeLink columns.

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
**Single plot** and **Single replay** show one reading. **Compare** displays
readings together or in separate panels. **Compare + Replay** replays them
together. Both comparison modes accept up to four readings. Use
`extra_scanpaths` to add C and D.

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

Open :material/share: **Share → Code → Recreate the figure** for the
Python or CLI code that draws the current figure. For imported datasets,
replace the placeholder paths with your own before running the code.
Outside the app, use `figure_code` in Python or add `--print-code python`
to a `render` command to see its Python equivalent.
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

Use `fig` from the first example or another Plotly figure. Save the
editable figure as `.json` to reopen it in the app or as `.html` for an
offline editor. Other supported extensions render the artwork. The SVG
export below requires Chrome, Chromium or Edge.

```python
recipe = sps.publication_figure(fig, name="Figure 2")
sps.save_publication(recipe, "figure-2.json")
sps.save_publication(recipe, "figure-2.svg")
```

::: scanpath_studio.api.publication_figure

::: scanpath_studio.api.save_publication

::: scanpath_studio.api.save_panel_proof

::: scanpath_studio.api.save_figure_layers

### Export bundles

Use `export_bundle` to save figures, replay videos and tables in one ZIP,
as in :material/file_export: **Export → Export bundle**. In `ExportOptions`,
choose the files and set `scope` to `AllTrials`, `OneTrial`, `OneParticipant`
or `OneText`. To list specific participant and trial ID pairs, use `SomeTrials`.

The example exports HTML figures and fixation tables for one participant.
For a public corpus, set `dataset_name` to its name in the app so the bundle
includes the corpus citation in `README.md` and `CITATION.bib`.

```python
words, fixations = sps.load_sample_data()
sps.export_bundle(
    words,
    fixations,
    "bundle.zip",
    options=sps.ExportOptions(
        include_png=False,
        include_svg=False,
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

Use `add_dataset` to save a dataset on this computer. Launch
`scanpath-studio` to inspect it. `app_link` returns a URL for a reading
with options such as `show_heatmap=True`. Open the URL while the
local app is running. Before using `remove_dataset`, export any annotations
you need. Removing a dataset deletes its saved annotations and metadata too.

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

Use `write_annotations` to tag readings for review in the app. To retrieve
the reviewer’s stars, tags and notes, call `read_annotations(dataset)`.
For flags and tags on individual fixations or words, pass `"fixations"`
or `"words"` as the second argument.

Both functions work with imported, built-in and public datasets such as
`"Sample data"`. Replace `"Pilot 3"` and the IDs below with a dataset on
your computer and a reading it contains.

```python
import pandas as pd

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
