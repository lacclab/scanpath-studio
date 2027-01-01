---
description: "Command-line reference for scanpath-studio: launch the app, or render scanpath figures from eye-tracking data headlessly, with every flag listed."
---

# CLI reference

Run `scanpath-studio` in a terminal to launch the app. To try a command
without opening the app, run
`scanpath-studio render --sample --screen Paragraph -o reading.html`.
This downloads **Sample data** on first use (about 13 MB). Open
`reading.html` in your browser.

| Command | What it does |
| --- | --- |
| [`scanpath-studio`](#launch-the-app), `run` | Launch the app |
| [`render`](#render) | Write one trial's scanpath, heatmap or replay to a file |
| [`export`](#export) | Write many trials' figures, replay videos and tables to one ZIP, as the app's Export bundle |
| [`publication`](#publication) | Export a saved figure recipe or open it as an offline editor |
| [`corpus`](#corpus) | Draw a chart from a CSV or Parquet table, optionally using a saved recipe |
| [`recipe`](#recipe) | Recalculate a Corpus Analysis table from the source data and a saved recipe, optionally drawing the chart |
| [`draft`](#draft) | Save a reading from Sample data as an editable drawing |
| [`texts`](#texts) | Write a CSV summary with one row per text |
| [`add`](#add) | Add your tables to the app's dataset list |
| [`remove`](#remove) | Remove a dataset you added from that list |
| [`annotations`](#annotations) | Read or write a dataset's annotations on trials, fixations and words |
| [`open`](#open) | Open a reading in the local app or print its link |
| [`cache`](#cache) | Show or clear the recovery cache |
| [`version`](#version) | Show the installed build. Add `--check` to look for updates. |
| [`cite`](#cite) | Print how to cite Scanpath Studio |

Each command takes `--help`, and `scanpath-studio --version` prints the version.
If you mistype a command, the CLI suggests the closest match.

## Publication

Download the editable file under **Save or open** to reproduce the figure with its crop, labels, caption and print settings.

```bash
scanpath-studio render --sample --screen Paragraph --width-mm 85 -o reading.publication.json
scanpath-studio publication reading.publication.json -o reading.html
scanpath-studio publication figure-2.json -o figure-2.pdf
```

Choose SVG, PDF, PNG or TIFF for artwork, or MP4 for a selected replay clip. Rendering these files requires a Chromium browser. The HTML editor is self-contained and can be used offline.

## Launch the app

```bash
scanpath-studio
scanpath-studio --server.port 8600
scanpath-studio --no-persist          # don't cache the session on this computer
scanpath-studio --download-dir D:\corpora  # where ⬇ Download saves public datasets
```

`scanpath-studio run …` is the same. Any other launch flag is passed on to
`streamlit run`.

The app listens on this computer only (`127.0.0.1`), and it has no login. To
serve it to other machines on a network you trust, pass
`--server.address 0.0.0.0`, or set `server.address` in a Streamlit
`config.toml` or `STREAMLIT_SERVER_ADDRESS`:

```bash
scanpath-studio --server.address 0.0.0.0
```

Served on a network, the app turns off the controls that read or write the
server's folders, because any visitor could use them. These are the *Data
directory* box, the :material/folder_open: folder picker, and ⬇ Download for
the public datasets and stimulus-image folders. On a lab server you trust, turn
them back on with `SCANPATH_LOCAL_FS=1`
(`SCANPATH_LOCAL_FS=1 scanpath-studio --server.address 0.0.0.0`).

## render

Use `render` to save a figure without starting the app. Run it with
`--list-trials` to find participant and trial IDs, or `--list-screens`
to find screens within a trial. If you omit both IDs, the command selects
the first available reading.

The output extension sets the format. Choose `.html` for an interactive
figure. Static `.png`, `.svg`, `.pdf` and `.tiff` files need Chrome, Chromium
or Edge. To install Chrome, run `plotly_get_chrome -y` once
(see the [FAQ](faq.md#export-fails)). The default design is **Scanpath**.
Use [figure flags](api.md#figure-options) to change it.

Figure flags use the Python option name with hyphens. For example, `show_text=False` is `--no-show-text`. Both switch positions can override a saved setting. Existing commands using spellings such as `--no-text` and `--word-boxes` still work.

To draw the reading saved with **Share → Settings file**, supply the settings file and the dataset it describes. The same command reads a bundle’s `plot_config.json`. Explicit flags override saved choices.

```bash
scanpath-studio render --sample --settings scanpath_studio_settings.json -o reading.html
scanpath-studio render --words words.csv --fixations fixations.csv --settings plot_config.json -o reading.svg
```

A file saved from the sample data can also be rendered with just `--settings` and `-o`, unless one of your own datasets on this computer is also named Sample data: the file then means yours. The CLI loads the sample data’s raw gaze when the saved view shows it. A saved comparison draws its scanpaths C and D too, with their own windows and styles; `--style-c`, `--fixation-index-range-c` and their D counterparts change them. For a comparison across datasets, give B’s tables with `--compare-words` and `--compare-fixations`, and those of a C or D from another dataset with `--compare-words-c` and `--compare-fixations-c` (`-d` for D); without them, that reading is left out with a warning. Add `--raw-gaze samples.csv` for recorded samples or `--sample-raw-gaze` for the sample data.

```bash
# List the trials to pick from
scanpath-studio render --sample --list-trials

# The sample data: each reading has several screens, so name the one to draw
scanpath-studio render --sample --screen Paragraph -o scanpath.html

# Your own data (replace p1 / t3 with IDs from --list-trials)
scanpath-studio render \
  --words ia.csv --fixations fixations.csv \
  --participant p1 --trial t3 --output scanpath.svg

# A draft file saved from the app's Draw a scanpath screen
scanpath-studio render --authoring authored-scanpath.json -o authored.html

# For a multi-trial draft, list the IDs and choose one reading
scanpath-studio render --authoring readings.json --list-trials
scanpath-studio render --authoring readings.json -p P02 -t authored-2 -o second.html

# A public dataset, loaded as the app loads it (downloaded on first use)
scanpath-studio render --potec ./potec --list-trials
scanpath-studio render --onestop ./onestop --onestop-variant public \
  --onestop-regime ordinary --onestop-part Paragraph --list-trials
scanpath-studio render --meco ./meco --meco-release l2_wave2 --list-trials

```

The Python API loads the same datasets with
[`load_potec`][scanpath_studio.dataio.potec.load_potec],
[`load_onestop`][scanpath_studio.dataio.onestop.load_onestop] and
[`load_meco`][scanpath_studio.dataio.meco.load_meco].

### Common tasks

| Goal | Flags |
| --- | --- |
| add a layer | `--word-boxes`, `--fixation-index`, `--heatmap` |
| hide a layer | `--no-text`, `--no-fixations`, `--no-saccades` |
| animate | `--animate`, optionally `--playback-speed X`; `-o` a `.html`, `.gif` or `.mp4`. The replay uses every styling flag it can draw and names the rest in a warning |
| set the screen size | Use `--canvas WIDTHxHEIGHT` in `render` to set the figure size in pixels. It also scales fractional positions such as Gazepoint’s `FPOGX` or Pupil Labs’ normalized coordinates. Use `--screen-size WIDTHxHEIGHT` for that conversion in `render`, `export` or `recipe`. Without a resolution, the conversion assumes 2560 × 1440 px. Use `--crop-to-data` for a tighter frame and `--crop-margin PX` to set the margin (default 5% of the data extent, at least 20 px). |
| read IDs from the file names | `--derive '(?P<participant>[^_]+)_fixations'` (a regex whose named groups become columns), `--derive-split _`, or a JSON rule; see [IDs in the file names](guides/loading-data/index.md#ids-in-file-names) |
| load tables as a saved import did | `--setup-file setup.json`, a file saved with the import screen's **Download setup file**: its mapping, column derivation, extra fields, character-box merge and screen. Its font and colors are not applied: give `--font-family`, `--text-color` and `--background-color` |
| merge character boxes into word boxes | `--merge-character-boxes`, for a `--words` table of one box per character |
| read `-99` as missing, or leave out repeated rows | `--missing-code -99` (repeat it for several codes), `--drop-repeated-rows` |
| read a text file that isn't recognized | `--delimiter space`, `--encoding cp1255`, `--no-header` ([text files](guides/loading-data/index.md#text-files)) |
| color fixations | `--color-by FIELD`, including a column of your own once `--keep-columns COLUMN…` carries it through loading |
| size fixations by duration | `--marker-size-scale sqrt\|linear\|log\|relative` (default `sqrt`), `--marker-duration-range LO HI` (ms, default `50 600`), `--marker-size-range MIN MAX` (px), `--show-duration-size-legend` (show the optional size key) |
| draw only part of a trial | `--fixation-index-range START:END` (1-based, both inclusive; `--animate` and comparisons honor it too) |
| draw the stimulus | `--stimulus-image PATH` for one image. `--show-stimulus-image` draws each trial's stimulus image, named in the `image_path` column (`--sample` ships its images). `--image-root DIR --image-pattern '{text_id}.png'` fills `image_path` from a folder |
| mark single fixations or words | `--selected-fixations 12,26`, with `--selected-fixation-symbol` and `--selected-fixation-color`; `--selected-words 4,5`, with `--selected-word-style` and `--selected-word-color`. Fixations go by their number in the trial, words by their word ID |
| highlight what you flagged or tagged in the app | `--annotations FILE`, exported from **Data Management** → **Annotations**, with `--fixation-flags flagged=highlight`, `--fixation-flags "tagged=highlight,tags=Review"` or `--highlight-column annotation_tags --highlight-tags Review` |
| smooth the heatmap | `--heatmap-style smoothed --heatmap-sigma 20` (σ in px; leave it out for an automatic σ) |
| style the word boxes | `--word-box-color`, `--word-box-line-opacity`, `--word-box-fill-color`, `--word-box-fill-opacity`. A fill opacity of 0 draws outlines only, and a line opacity of 0 the fill only |
| size the figure | `--width PX` and `--height PX` enlarge or shrink the whole figure, text included: `--width 2560` writes a PNG 2560 pixels wide. `--scale X` multiplies the size (default 2, or 1 beside a width or height). For print, `--width-mm MM` or `--width-in IN` with `--dpi N` (default 300) |
| add a title and caption | `--title`, `--caption` |
| write each layer to its own file | `--separable-layers` |
| print the equivalent code | `--print-code python` (or `cli` / `both`), plus `--print-code-explicit` |

Hover fields appear in the order you list them. For a column named
`pupil, left`, preserve the comma with
`--keep-columns 'pupil, left' --fixation-hover-fields-json '["duration_ms","pupil, left"]'`.
Use `--fixation-hover-fields-json '[]'` to clear that selection. The Words
layer accepts `--word-hover-fields-json` in the same way.

### Compare two scanpaths

`--compare-participant ID --compare-trial ID` selects the second reading, B.
Each ID is its own flag, so a colon in a trial ID needs no escaping:
`--compare-participant B --compare-trial 'round:2'`.

```bash
# Two participants on the same paragraph, overlaid
scanpath-studio render --sample -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --compare-participant l7_183 --compare-trial l7_183_2_1_1_Ele --compare-screen Paragraph -o compare.html

# The same overlay, drawing only B's word boxes and text
scanpath-studio render --sample -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --compare-participant l7_183 --compare-trial l7_183_2_1_1_Ele --compare-screen Paragraph --compare-stimulus b \
  -o compare_b.html

# Side by side: each panel draws its trial's stimulus
scanpath-studio render --sample -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --compare-participant l7_183 --compare-trial l7_183_2_1_1_Ele --compare-screen Paragraph \
  --compare-layout side-by-side -o compare.svg

# A style for each scanpath
scanpath-studio render --sample -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --compare-participant l7_183 --compare-trial l7_183_2_1_1_Ele --compare-screen Paragraph \
  --style-a fixation_color=#D55E00,fixation_opacity=0.5 --style-b saccade_style=dash \
  -o compare_styled.html

# Four scanpaths: B, then C and D from the loaded dataset
scanpath-studio render --sample -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --compare-participant l7_183 --compare-trial l7_183_2_1_1_Ele --compare-screen Paragraph \
  --compare-extra l37_273:l37_273_2_1_2_Ele --compare-extra l7_183:l7_183_2_1_2_Ele \
  --compare-layout side-by-side -o compare_four.html

# B from a second dataset
scanpath-studio render --words ia.csv --fixations fix.csv -p p1 -t t1 \
  --compare-participant p1 --compare-trial t1 \
  --compare-words other/ia.csv --compare-fixations other/fix.csv \
  --compare-dataset-name "Our lab" \
  --canvas 1680x1050 --compare-canvas 1680x1050 \
  -o cross.html
```

| Goal | Flags |
| --- | --- |
| pick B | `--compare-participant ID --compare-trial ID` |
| add scanpaths C and D (up to four in all) | `--compare-extra PARTICIPANT:TRIAL`, once for C and again for D, from the loaded dataset unless its own tables are given (see "take C or D from another dataset"); a colon inside the participant is written `\:`. C and D take their colours from `--palette` and keep every fixation unless given their own flags (next row) |
| style, filter or window C and D | `--style-c SPEC` / `--style-d SPEC` ([keys below](#style-keys)), `--fixation-flags-c SPEC` (as `--fixation-flag`), `--saccade-types-c CLASSES`, `--fixation-index-range-c START:END`, and the same with `-d`; each needs its `--compare-extra` |
| name C and D in the legend | `--compare-extra-label LABEL`, C's then D's; an empty one keeps that reading's default name |
| pick each screen of a multipart trial | `--screen ID` (A), `--compare-screen ID` (B), `--compare-extra-screen ID` (C, then D); each defaults to its trial's first screen |
| arrange the panels | `--compare-layout {overlay,side-by-side,stacked}` (default `overlay`) |
| choose whose stimulus an overlay draws | `--compare-stimulus {both,a,b,c,d}` (default `both`) |
| name the two scanpaths | `--label-a TEXT --label-b TEXT` (both or neither) |
| style each scanpath | `--style-a SPEC`, `--style-b SPEC`, `--style-c SPEC`, `--style-d SPEC` ([keys below](#style-keys)) |
| leave out the A/B legend | `--no-compare-legend` |
| give B a separate stimulus image (side by side or stacked) | `--stimulus-image-b PATH`, with `--stimulus-image-size-b WxH` / `--stimulus-image-origin-b X,Y` |
| take B from another dataset | `--compare-words PATH… --compare-fixations PATH…`, plus `--compare-raw-gaze PATH…` and `--compare-dataset-name NAME` |
| take C or D from another dataset | `--compare-words-c PATH… --compare-fixations-c PATH…`, plus `--compare-raw-gaze-c`, `--compare-word-schema-c` / `--compare-fixation-schema-c` / `--compare-raw-gaze-schema-c`, `--compare-derive-c` / `--compare-derive-split-c`, `--compare-dataset-name-c` and `--compare-canvas-c`, read as B's are; the same with `-d` for D |
| map B's columns yourself | `--compare-word-schema JSON`, `--compare-fixation-schema JSON`, `--compare-raw-gaze-schema JSON`, as `--word-schema` and its siblings map A's |
| read B's IDs from its file names | `--compare-derive REGEX` / `--compare-derive-split _`, as `--derive` reads A's |
| set the two screen sizes | `--canvas WxH`, `--compare-canvas WxH` |
| replay both on one clock | add `--animate` (an `.html`, `.gif` or `.mp4` output) |

`--label-a` / `--label-b` and `--style-a` / `--style-b` apply to the
`--animate` replay too.

#### Style keys

`--style-a` to `--style-d` take a comma-separated `KEY=VALUE` list and can be
repeated. They are the app's *Scanpath A* to *Scanpath D* rows,
`compare_scanpaths`'s `style_a` / `style_b` and `CompareScanpath`'s `style`. A key left out keeps that
scanpath's default.

| Key | Value | Left out |
| --- | --- | --- |
| `fixation_color` | `#RRGGBB` | that scanpath's default |
| `saccade_color` | `#RRGGBB` | that scanpath's default |
| `word_box_color` | `#RRGGBB`, the outline of that scanpath's word boxes | its `fixation_color` |
| `word_box_fill_color` | `#RRGGBB`, the boxes' fill | `--word-box-fill-color` |
| `word_box_line_opacity`, `word_box_fill_opacity` | 0–1 | `--word-box-line-opacity`, `--word-box-fill-opacity` |
| `raw_gaze_color` | `#RRGGBB`, that scanpath's raw-gaze samples | its `fixation_color` |
| `heatmap_colorscale` | a Plotly color scale; the range stays shared, and two different scales get a color bar each | `--heatmap-colorscale` |
| `saccade_style` | `solid`, `dash`, `dot` or `dashdot` | that scanpath's default |
| `saccade_width` | px | that scanpath's default |
| `marker_size_range` | `MIN:MAX` | that scanpath's default |
| `fixation_opacity` | 0–1 | that scanpath's default |
| `hollow_fixations` | `on` or `off` (or `true` / `false`) | that scanpath's default |

The `--animate` replay draws one set of word boxes and ignores the per-reading `word_box_*` keys. It uses each reading’s `raw_gaze_color` for its samples.

#### What a comparison can't combine

- A comparison uses one screen per reading. Choose A’s screen with
  `--screen` and B’s with `--compare-screen`. Use `--compare-extra-screen`
  for C and repeat it for D. Each ID belongs to its own trial, so the
  readings can use different screens or datasets. Use `--all-screens`
  or `--screens` only for a single reading.
- **An overlay of two datasets needs matching canvases.** On two different
  canvases, `--compare-layout overlay` exits with an error, and so does
  `--animate`, which replays both scanpaths in one coordinate space. Use
  `--compare-layout side-by-side` or `stacked`, without `--animate`. Two
  screens of one dataset with different canvases are refused the same way.
  Nothing is rescaled.
- Without `--compare-canvas`, the second dataset's screen size is estimated
  from its data, as A's is when neither `--canvas` nor a built-in source gives
  one. The data rarely spans the whole screen, so give both screen sizes when
  you know them.
- A second dataset can only be loaded from files. In Python,
  [`compare_scanpaths`][scanpath_studio.api.compare_scanpaths] takes B's frames
  directly, so any dataset you can load can be B.

### Raw gaze

`--raw-gaze PATH…` reads a Raw gaze table, with its columns auto-detected like
`--fixations`, and draws the plotted trial's samples under the fixations. With
a comparison it covers both scanpaths, each in its scanpath's color.
`--compare-raw-gaze PATH…` gives B's samples when B comes from another
dataset. With the sample data, `--sample-raw-gaze` draws the recorded samples
for the selected reading. Add `--animate` to replay timestamped screen positions.
The current point disappears during tracking loss unless you pass `--gaze-hold`.
`--show-raw-gaze-legend` names the samples in the legend, which they leave out by default. For a trail, use `--gaze-history trail --gaze-trail-ms 250`. For every position
reached so far, use `--gaze-history all`. Either history can use `--gaze-fade`.

One reading's samples are colored by time, with a color bar in seconds since the
first sample. `--no-raw-gaze-colorbar` leaves the bar out, and the
`--raw-gaze-colorbar-…` flags set its look. `--raw-gaze-color-mode one-color` draws
all samples in `--raw-gaze-color`.

```bash
scanpath-studio render --sample -p l37_273 -t l37_273_2_2_2_Adv --screen Paragraph \
  --sample-raw-gaze --raw-gaze-opacity 0.4 -o raw_gaze.html
```

To plot the same reading's pupil area over its recorded clock, use
`--x-field timestamp_ms --y-field pupil_area` with `--sample-raw-gaze`.

To follow the samples through the text by word number, use
`--x-field @elapsed_seconds --y-field word_id`. Each sample is on the word
whose box it falls in, also when your Raw gaze table has a Word ID column.
Samples outside every word box are not drawn.

When `--raw-gaze` is the only input, it is the dataset. `--list-trials` lists
its trials, and `render` draws the chosen trial's samples as recorded. Use `--animate` for timestamped samples or choose a static plot to inspect samples recorded without timestamps.

```bash
scanpath-studio render --raw-gaze gaze_samples.csv --list-trials
scanpath-studio render --raw-gaze gaze_samples.csv -t t3 -o samples.png
```

### Multipart trials and many trials

Use `render` to save the screens of one trial. To save several trials in
a ZIP, use [`export`](#export), the equivalent of :material/file_export:
**Export → Export bundle**.

For a trial with several screens, use `--list-screens` to see their IDs.
Choose one with `--screen` or save a separate file for each with
`--all-screens`. The suffix `__screen-001-<id>` gives the screen’s position
and ID. `--screens Title,Paragraph` saves just those screens with their
original numbers. If the tables have no screen column, use
`--trial-screens-manifest manifest.json` to assign rows to screens.

```bash
scanpath-studio render --words ia.csv --fixations fix.csv --list-screens
scanpath-studio render --words ia.csv --fixations fix.csv \
  -p p1 -t t3 --screen question -o question.svg
scanpath-studio render --words ia.csv --fixations fix.csv \
  -p p1 -t t3 --all-screens --animate --screen-transition recorded \
  -o replay.html
```

### When a column isn't recognized

Column names are auto-detected (EyeLink, Tobii, SMI, Pupil Labs, Gazepoint, OGAMA,
popEye and snake_case spellings; see
[every name](guides/loading-data/column-names.md)). When one isn't, `render` stops and prints which field it
could not find, the names it looked for, the columns your table has, and a
mapping to start from. Pass that mapping back as JSON, inline or as a path to
a `.json` file, with `--word-schema` (the `--words` table) and/or
`--fixation-schema` (the `--fixations` table).

```bash
scanpath-studio render --words ia.csv --fixations fix.csv \
  --word-schema '{"trial": "TRIAL_LABEL", "word_id": "IA_ID", "text": "IA_LABEL",
                  "left": "IA_LEFT", "right": "IA_RIGHT", "top": "IA_TOP", "bottom": "IA_BOTTOM"}' \
  --fixation-schema fixation_schema.json -o scanpath.html
```

A mapping replaces auto-detection for that table, so it has to name every
required field, not only the one that failed. It is the same dict
`load_scanpath_data(word_schema=…, fixation_schema=…)` takes in Python. A second
dataset's tables in a comparison take theirs as `--compare-word-schema`,
`--compare-fixation-schema` and `--compare-raw-gaze-schema`.

A time column whose header does not name its unit can declare it in the
mapping, beside the column: `"duration": "dur", "duration_unit": "s"` reads
`dur` as seconds. The units are `ms`, `s`, `us` and `ns`, for `duration`,
`timestamp` and `screen_timestamp` (`timestamp` on raw gaze). Without one, the
header's unit (`dur [s]`) or milliseconds is used.

## render flags

Every `render` flag, generated from the command's parser, with the defaults
and help that `--help` prints. The figure flags are grouped like the
[figure options](api.md#figure-options) they set.

```python exec="true" idprefix="flags-"
from docs_support import cli_reference

print(cli_reference("render", heading="###"))
```

## export

`export` writes many trials' figures, replay videos and tables into one ZIP: the bundle the
app's :material/file_export: **Export** → **Export bundle** builds from the same
choices, with an `index.csv` of every file, a `README.md` and the citation. In
Python, use [`export_bundle`][scanpath_studio.api.export_bundle].

```bash
scanpath-studio export --sample -o bundle.zip --formats html \
  --tables fixations,word-measures --combine-trials -p l7_183 --screens Paragraph
scanpath-studio export --words ia.csv --fixations fix.csv -o bundle.zip \
  --trial-metadata trials.csv --path-pattern '{trials.condition}/{trial_id}/{artifact}.{ext}' \
  --heatmap
scanpath-studio export --sample -o two.zip --formats html \
  --trials l7_183:l7_183_2_1_1_Ele l37_273:l37_273_2_2_2_Adv
scanpath-studio export --sample -o videos.zip --formats mp4 \
  -p l7_183 --screens Paragraph --playback-speed 2 --frame-cap 250
```

By default, `export` includes every trial. Use `-p` for one participant,
`-p` and `-t` for one reading, or `--text` for one text. For a custom set,
list `PARTICIPANT:TRIAL` pairs after `--trials`.

Use the same [figure flags as `render`](#render-flags). Add `mp4` or `gif`
to `--formats` for replay videos and use the playback flags from
`render --animate`. HTML figures need no extra software. PNG, SVG, PDF,
TIFF and videos require Chrome, Chromium or Edge.

If a file fails, the command still writes the successful files to the ZIP
and exits with an error naming the failure. Check `index.csv` in the ZIP
for any missing figures or videos.

In the app, **Code for this bundle** in the Export bundle panel shows the
`export` command for the figure and the choices on screen. `--print-code python`
(or `cli` / `both`) prints the equivalent code for the command you ran, and
`--print-code-explicit` spells out every option in it.

```python exec="true"
from docs_support import cli_reference

print(cli_reference("export"))
```

## corpus

`corpus` draws a chart from a CSV or Parquet table, as
[`plot_corpus_figure`][scanpath_studio.api.plot_corpus_figure] does. For
`--kind profile` the CSV needs `word_id` and `value` columns.

```bash
scanpath-studio corpus --input profile.csv --kind profile --output profile.svg
```

For a per-trial trend, use `--kind trend` with `trial_index` and `value`
columns. The optional `sem` column supplies the shaded band, as `lo` and `hi` do
for a profile. Without them, the chart has no band. For a group
trend with individual lines, leave `participant_id` blank on the summary
rows and fill it on each participant's rows.

```bash
scanpath-studio corpus --input trend.parquet --kind trend \
  --measure-label "Total fixation duration (ms)" -o trend.html
```

[Code for this chart](guides/corpus-workspace/index.md#redraw-a-chart-in-code)
in Corpus Analysis supplies the table and command for the chart on screen.

To draw an overview CSV, pass its grouping column with `--series-col`. For
example, this draws participant means and their observed ranges from a summary
whose ID column is named `reader`.

```bash
scanpath-studio corpus --input overview.csv --kind overview --series-col reader \
  --measure-label "Total fixation duration (ms)" -o overview.html
```

The default range uses the `lo` and `hi` columns. For an overview exported
with **Spread** set to **SD**, add `--overview-spread sd`. The chart draws the
mean ± one sample standard deviation from the `sd` column. A blank SD leaves
the mean visible without an error bar. For an overview exported with **Spread**
set to **None**, or a table with one value per group, such as the word counts
`texts` writes, `--overview-spread none` draws the dots alone and needs neither:

```bash
scanpath-studio texts --sample -o texts.csv
scanpath-studio corpus --input texts.csv --kind overview --overview-spread none \
  --series-col "Text ID" --value-col "# Words" --measure-label "Number of words" \
  -o words.html
```

`--kind ranked` draws the same table with every group side by side, from the
lowest mean to the highest, instead of the 12 highest. `--row-label` says what the
groups are. `--kind means` draws one bar per group, with an error bar as long as
its `error` column to either side; `--spread-label SEM` says what that length is
(SD unless you name it).

```bash
scanpath-studio corpus --input overview.csv --kind ranked --series-col reader \
  --row-label Participants --measure-label "Total fixation duration (ms)" -o all.html
```

A `--kind feature` chart draws a straight trend line. `--feature-line mean` draws
the mean of the words along the feature instead, and `--feature-jitter` spreads
the dots of a whole-number feature sideways.

To redraw a saved chart, pass the CSV with `--input` and its JSON recipe
with `--recipe`. Layout flags override the saved size, fonts, titles, ticks,
axis ranges, legend or dot sizes. In the example below, `--chart-title ''`
removes the title and `--y-axis-title-position above` moves the axis title
above the plot.

```bash
scanpath-studio corpus --input profiles.csv --recipe profiles.recipe.json \
  --chart-title '' --y-axis-title-position above -o profiles.pdf
```

```python exec="true"
from docs_support import cli_reference

print(cli_reference("corpus"))
```

## recipe

Recreate an **Overview**, **Text characteristics**, **Cohort profile**, **Measure vs feature**,
**Difference word profile** or **Overlaid word profiles** CSV from its downloaded JSON recipe and source
tables, and with `--figure` its chart. Recipes include the original column mappings. If raw gaze
supplied the text IDs used by a metadata filter, pass its files with `--raw-gaze`.
The command identifies any missing metadata or annotation input and verifies
the regenerated CSV against the checksum in the recipe when available.

```bash
scanpath-studio recipe profile.recipe.json --words words.csv --fixations fixations.csv -o profile.csv
scanpath-studio recipe profile.recipe.json --sample -o profile.csv
scanpath-studio recipe difference.recipe.json --words words.csv --fixations fixations.csv \
  --compare-sample -o difference.csv
```

If **Groups** compared two datasets, also supply the second dataset’s
files with `--compare-words` and `--compare-fixations`, or use
`--compare-sample` for Sample data. The recipe supplies the column
mapping. The CLI accepts one additional dataset. For more, use
`run_analysis_recipe(compared_datasets=…)` in Python.

```python exec="true"
from docs_support import cli_reference

print(cli_reference("recipe"))
```

## draft

Write a [Sample data](guides/loading-data/index.md) reading as a drawing draft:
its paragraph in the screen's own lines and its fixations, the JSON the app's
**Draw a scanpath** editor saves. Edit it, render it with `render --authoring`,
or open it in the app with **Load a saved draft**.

```bash
scanpath-studio draft --sample l7_183 2_2_5_Ele -o wolves.json
scanpath-studio render --authoring wolves.json -o wolves.png
```

```python exec="true"
from docs_support import cli_reference

print(cli_reference("draft"))
```

## texts

Write the **Texts** table of Data Management → **Tables** as CSV: one row per
text, with its readers, its words, the mean of each word feature over them and
the text. `--screen` counts and averages one screen of each text, as the
table's **Screen** picker does. In Python, use
[`list_texts`][scanpath_studio.api.list_texts].

```bash
scanpath-studio texts --sample --screen Paragraph -o texts.csv
```

```python exec="true"
from docs_support import cli_reference

print(cli_reference("texts"))
```

## add

Use `add` to save tables for the app on your computer. This command
works only with a local installation. The next time you start
`scanpath-studio`, it opens the new dataset. If the app is already
running, reload the tab before making further edits. Changes made in
that tab between the command and the reload won’t be saved.

```bash
scanpath-studio add "Pilot 3" --words ia.csv --fixations fixations.csv --canvas 1920x1080
scanpath-studio add "Pilot 3" --words ia.csv --fixations fixations_v2.csv --replace
```

Adding a dataset under an existing name fails unless you pass `--replace`.
This replaces the full set of tables, so include any unchanged tables you
still need, such as `ia.csv` above. The dataset keeps its annotations,
metadata tables, share links, description and recording setup unless you
supply a new description or screen.

For a new dataset, set the screen with `--canvas` or a `--setup-file` that
records it. Otherwise the app uses the recorded resolution or estimates
it from the data. In Python, use [`add_dataset`][scanpath_studio.api.add_dataset].

Like **Add dataset**, `add` saves a compressed copy of your files with the
dataset, so **Edit dataset** can read them again under another mapping. The
copy takes space in the cache folder and never leaves the app: exports, Share
links and setup files never include it. A dataset added with
`--trial-screens-manifest` keeps no copy.

```python exec="true"
from docs_support import cli_reference

print(cli_reference("add"))
```

## remove

Use `remove` for a dataset you added in the app or with `add`. This also
deletes its saved annotations, metadata tables and description. Export
any annotations you need first. Built-in and public datasets cannot be
removed this way. If you remove the active dataset, the app uses its
default selection the next time it opens.

```bash
scanpath-studio remove "Pilot 3"
scanpath-studio remove "Pilot 3" --missing-ok   # no error if it isn't there
```

In Python, use [`remove_dataset`][scanpath_studio.api.remove_dataset].

```python exec="true"
from docs_support import cli_reference

print(cli_reference("remove"))
```

## open

`open` opens the app on a dataset you added, or one the app has itself (the
sample data, a public corpus), at a reading, with the figure set
by the same flags [`render`](#render-flags) takes. If the app is running on this
computer, the link opens in your browser. Otherwise `open` starts the app and
opens the link once it is up. `--print` prints the link instead.

```bash
scanpath-studio open "Pilot 3" -p p07 -t t12
scanpath-studio open "Pilot 3" -p p07 -t t12 --heatmap --saccade-style dash --print
```

:material/share: **Share** → **Code** → **Open it in the app** writes a command
that opens the same view as **Share** → **Link**. It uses `--link-param` for
settings such as a second reading or a title pattern. Repeat the flag for
each setting, using plain text without URL encoding.

```bash
scanpath-studio open "Pilot 3" -p p07 -t t12 --link-param compare=p08:t12 --link-param layout=Overlay
```

Commands from **Share → Code** include the link’s version of the default
settings. If you write a command without that version, unspecified
settings keep their current values in the app.

A link contains no files. An imported dataset must already be in the
app’s list. On another computer, [import the same tables](faq.md#can-someone-else-open-my-share-link)
first. `open` rejects `render` file inputs, output paths and
`--stimulus-image`. Use `--show-stimulus-image` to display the dataset’s
own images.

Use `--match FIELD` to open **Comparisons** in Full mode. Supply a column
name from the dataset. With a participant column and a mapped Text ID,
you can also use `same_text` or `same_participant`.

In the grid, `--match-columns 3` shows three panels per row and
`--match-selected` puts the selected trial first. Use `--match-view overlay`
to draw the selected trial and the compatible matches on the current page
together.

Set the trial summary fields in order with
`--trial-summary-fields participant_id,@fixation_count` or hide them with
`--trial-summary-fields-json '[]'`. In Python, use
[`app_link`][scanpath_studio.api.app_link].

```python exec="true"
from docs_support import cli_reference

print(cli_reference("open"))
```

## annotations

Use `annotations` with an imported, built-in or public dataset such as
`"Sample data"`. Trials can have stars, tags and notes. Fixations and words
can have flags and tags.

For a complete copy, use `annotations export` with a `.json` output path.
This produces the same file as **Data Management → Annotations → Export**.
A `.csv` output gives one row per annotated trial by default. With
`--table fixations` or `--table words`, each row identifies one annotated
fixation or word and includes `flagged` and `tags`. Fixation rows also
include position, onset, duration and word. Word rows include the text.

`annotations import` reads JSON or CSV. In a CSV, include `participant_id`
and `trial_id`. Add `screen_id` to specify a screen. Separate tags with
semicolons and leave semicolons out of individual tags.

- For trials, include any of `star`, `tags` and `note`. The importer also
  accepts `favorite` for `star`.
- For fixations, add `fixation_id` and optionally `eye`. For words, add
  `word_id`. In either case, use `flagged` or `tags` to mark the item.
  If you omit the screen or eye, the annotation applies to every matching
  item across those screens or eyes in the trial.

By default, the CLI adds tags to existing tags and updates any star, note
or flag you supply. Blank cells leave saved values unchanged. In the app,
**Import** lets you keep or replace each complete annotation.

With `--replace`, a JSON file replaces all annotations. A CSV replaces
only the type it contains (trials, fixations or words). Within that scope,
annotations missing from the file are deleted.

The command lists and skips unknown trials, fixations and words and
refuses replacement if nothing matches. For a public corpus or hand-drawn
sample, it saves every entry without checking the IDs. Reload any open
app tab to see the changes.

```bash
scanpath-studio annotations import "Pilot 3" qc_flags.csv
scanpath-studio annotations export "Pilot 3" -o annotations.json
scanpath-studio annotations export "Pilot 3" --table fixations -o fixations.csv
```

In Python, use [`write_annotations`][scanpath_studio.api.write_annotations] and
[`read_annotations`][scanpath_studio.api.read_annotations].

### annotations export

```python exec="true"
from docs_support import cli_reference

print(cli_reference("annotations export"))
```

### annotations import

```python exec="true"
from docs_support import cli_reference

print(cli_reference("annotations import"))
```

## cache

A local or desktop run saves your session on your computer, so a refresh or a
restart resumes where you left off. It saves uploaded datasets, with a
compressed copy of the files a dataset was added from where it keeps one
([which keep one](guides/loading-data/index.md#manage-datasets)), column
mappings, view settings, saved designs, metadata tables and annotations.
`cache` shows what is stored and can delete it.

```bash
scanpath-studio cache            # datasets, rows, size, folder, last written
scanpath-studio cache --path     # just the folder
scanpath-studio cache --json     # the same status as JSON
scanpath-studio cache --clear    # delete the recovery cache
```

```python exec="true"
from docs_support import cli_reference

print(cli_reference("cache"))
```

Open **:material/database: Data Management → Dataset library** to see the same information. A
running app writes a new copy at its next change, so clear the cache with the
app closed.

| To | Use |
| --- | --- |
| turn caching off for one launch | `scanpath-studio --no-persist` |
| turn it off wherever the variable is set | `SCANPATH_STUDIO_PERSIST=0` |
| move the folder | `SCANPATH_STUDIO_STATE_DIR` |

Hosted deployments do not cache by default.

## version

`version` says which build this is and how it was installed. `--check` also
asks GitHub whether a newer release is out and says how to update your install.
Only `--check` uses the network.

```bash
scanpath-studio version           # the build, and how it was installed
scanpath-studio version --check   # …and whether a newer release is out
```

```python exec="true"
from docs_support import cli_reference

print(cli_reference("version"))
```

Between releases the version names the build: `0.35.0.post3+g8f18219` is three
commits after 0.35.0, at commit `8f18219`. In a local install or the desktop
app, open **:material/help: Help → :material/info: About & citation → App details →
:material:update: Check for updates**. In Python, call
[`check_for_updates`][scanpath_studio.api.check_for_updates].

## cite

`cite` prints how to cite Scanpath Studio. `--corpus` adds the citation of the
public corpus you used.

```bash
scanpath-studio cite                           # BibTeX
scanpath-studio cite --format apa --corpus onestop
scanpath-studio cite --format credit           # one sentence for a figure caption
```

```python exec="true"
from docs_support import cli_reference

print(cli_reference("cite"))
```

You don't have to add the citation to your files by hand: every figure `render`
writes carries it in its file metadata. The same entries are
[`cite`][scanpath_studio.api.cite] in Python.

## Environment variables

These change how an installed or self-hosted copy behaves. Set them before
starting the app, for example `SCANPATH_STUDIO_PERSIST=0 scanpath-studio`.
An on/off variable reads `1`, `true`, `yes` or `on` as on and `0`, `false`,
`no` or `off` as off, in any case; the same spellings work for a link's on/off
params and for `hollow_fixations` in `--style-a` / `--style-b`.

| Variable | What it does |
| --- | --- |
| `SCANPATH_STUDIO_PERSIST` | `0` turns off the on-device recovery cache ([cache](#cache)) |
| `SCANPATH_STUDIO_STATE_DIR` | moves the recovery cache's folder |
| `SCANPATH_STUDIO_DOWNLOAD_DIR` | the folder public corpora download into, unless one is chosen on the Data page; the sample data always downloads here |
| `SCANPATH_STUDIO_DATA_HOME` | the per-user data folder an installed copy uses |
| `SCANPATH_LOCAL_FS` | `1` keeps the folder controls on when the app is served on a network, `0` turns them off everywhere ([Launch the app](#launch-the-app)) |
| `SCANPATH_DATA_ROOT` | keeps every folder path inside this one |
| `SCANPATH_OPEN_EMPTY` | `1` starts a session with no dataset open, as an installed copy does; `0` opens the default dataset, as the online app does |
| `SCANPATH_PUBLIC_DATASETS` | `0` hides the Public datasets source |
| `SCANPATH_MAX_UPLOAD_MB` | a lower upload limit, in MB, for a dataset's files together; a zip counts as its tables' unzipped size |
| `SCANPATH_ZIP_MAX_MEMBER_GB` | the largest file a zip may unpack to (default 32) |
| `SCANPATH_ZIP_MAX_TOTAL_GB` | the most a whole zip may unpack to (default 64) |
| `SCANPATH_ZIP_MAX_RATIO` | how far a large zip may expand before it is refused (default 200×) |
