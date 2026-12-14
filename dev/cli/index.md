# CLI reference

`scanpath-studio` launches the app. Use these commands to create figures and manage saved work without opening the app:

| Command                                     | What it does                                                                 |
| ------------------------------------------- | ---------------------------------------------------------------------------- |
| [`scanpath-studio`](#launch-the-app), `run` | Launch the app                                                               |
| [`render`](#render)                         | Write one trial's scanpath, heatmap or replay to a file                      |
| [`export`](#export)                         | Write many trials' figures and tables to one ZIP, as the app's Export bundle |
| [`publication`](#publication)               | Export a saved figure recipe or open it as an offline editor                 |
| [`corpus`](#corpus)                         | Render a corpus figure from a tidy CSV you already have                      |
| [`recipe`](#recipe)                         | Recreate a cohort profile CSV from its saved recipe                          |
| [`add`](#add)                               | Add your tables to the app's dataset list                                    |
| [`remove`](#remove)                         | Remove a dataset you added from that list                                    |
| [`annotations`](#annotations)               | Read or write a dataset's favorites, tags and notes                          |
| [`open`](#open)                             | Open the app on a dataset you added, at a reading and figure                 |
| [`cache`](#cache)                           | Show or clear the recovery cache                                             |
| [`version`](#version)                       | Show the build, and whether a newer release is out                           |
| [`cite`](#cite)                             | Print how to cite Scanpath Studio                                            |

Each command takes `--help`, and `scanpath-studio --version` prints the version. If you mistype a command, the CLI suggests the closest match.

## Publication

Download the editable file under **Save or open** to reproduce the figure with its crop, labels, caption and print settings.

```
scanpath-studio render --sample --screen Paragraph --width-mm 85 -o reading.publication.json
scanpath-studio publication reading.publication.json -o reading.html
scanpath-studio publication figure-2.json -o figure-2.pdf
```

Choose SVG, PDF, PNG or TIFF for artwork, or MP4 for a selected replay clip. Rendering these files requires a Chromium browser. The HTML editor is self-contained and can be used offline.

## Launch the app

```
scanpath-studio
scanpath-studio --server.port 8600
scanpath-studio --no-persist          # don't cache the session on this computer
scanpath-studio --download-dir D:\corpora  # where ⬇ Download saves public datasets
```

`scanpath-studio run …` is the same. Any other launch flag is passed on to `streamlit run`.

The app listens on this computer only (`127.0.0.1`), and it has no login. To serve it to other machines on a network you trust, pass `--server.address 0.0.0.0`, or set `server.address` in a Streamlit `config.toml` or `STREAMLIT_SERVER_ADDRESS`:

```
scanpath-studio --server.address 0.0.0.0
```

Served on a network, the app turns off the controls that read or write the server's folders, because any visitor could use them. These are the *Data directory* box, the folder picker, and ⬇ Download for the public datasets and stimulus-image folders. On a lab server you trust, turn them back on with `SCANPATH_LOCAL_FS=1` (`SCANPATH_LOCAL_FS=1 scanpath-studio --server.address 0.0.0.0`).

## render

`render` writes one trial to a file without opening the app. The file extension sets the format: `.html` opens as an interactive figure in your browser, while `.png`, `.svg` and `.pdf` need Chrome, Chromium or Edge (or run `plotly_get_chrome -y` once; see the [FAQ](https://lacclab.github.io/scanpath-studio/dev/faq/#export-fails)). The figure is the app's Scanpath design unless a flag changes it, and every [figure option](https://lacclab.github.io/scanpath-studio/dev/api/#figure-options) has a flag.

Figure flags use the Python option name with hyphens. For example, `show_word_labels=False` is `--no-show-word-labels`. Both switch positions can override a saved setting. Existing commands using spellings such as `--no-text` and `--word-boxes` still work.

To draw the reading saved with **Share → Settings file**, supply the settings file and the dataset it describes. The same command reads a bundle’s `plot_config.json`. Explicit flags override saved choices.

```
scanpath-studio render --sample --settings scanpath_studio_settings.json -o reading.html
scanpath-studio render --words words.csv --fixations fixations.csv --settings plot_config.json -o reading.svg
```

A file saved from the sample data can also be rendered with just `--settings` and `-o`, unless one of your own datasets on this computer is also named Sample data: the file then means yours. The CLI loads the sample data’s raw gaze when the saved view shows it. A saved comparison draws its scanpaths C and D too, with their own windows and styles, when they come from A’s dataset; `--style-c`, `--fix-index-range-c` and their D counterparts change them. For a comparison across datasets, give B’s tables with `--compare-words` and `--compare-fixations`. Add `--raw-gaze samples.csv` for recorded samples or `--sample-raw-gaze` for the sample data.

```
# List the trials to pick from
scanpath-studio render --sample --list-trials

# The sample data: each reading has several screens, so name the one to draw
scanpath-studio render --sample --screen Paragraph -o scanpath.html

# The example study: generated readings by fictional readers, a passage and
# a question screen each
scanpath-studio render --example -p p04 -t fisherman --screen passage -o hebrew.html

# Your own data (replace p1 / t3 with IDs from --list-trials)
scanpath-studio render \
  --words ia.csv --fixations fixations.csv \
  --participant p1 --trial t3 --output scanpath.svg

# A draft file saved from the app's Draw a scanpath screen
scanpath-studio render --authoring authored-scanpath.json -o authored.html

# A public dataset, loaded as the app loads it (downloaded on first use)
scanpath-studio render --potec ./potec --list-trials
scanpath-studio render --onestop ./onestop --onestop-variant public \
  --onestop-regime ordinary --onestop-part Paragraph --list-trials
```

The Python API loads the same datasets with load_potec and load_onestop.

### Common tasks

| Goal                             | Flags                                                                                                                                                                                                                                                 |
| -------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| add a layer                      | `--word-boxes`, `--fixation-index`, `--heatmap`                                                                                                                                                                                                       |
| hide a layer                     | `--no-text`, `--no-fixations`, `--no-saccades`                                                                                                                                                                                                        |
| animate                          | `--animate`, optionally `--playback-speed X`; `-o` a `.html`, `.gif` or `.mp4`. The replay uses every styling flag it can draw and names the rest in a warning                                                                                        |
| set the screen size              | `--canvas WIDTHxHEIGHT`. `--crop-to-data` frames the data instead of the whole screen, with `--crop-margin PX` around it (default: 5% of the data's extent, at least 20 px)                                                                           |
| color fixations                  | `--color-by FIELD`, including a column of your own once `--keep-columns COLUMN…` carries it through loading                                                                                                                                           |
| size fixations by duration       | `--marker-size-scale sqrt\|linear\|log\|relative` (default `sqrt`), `--marker-duration-range LO HI` (ms, default `50 600`), `--marker-size-range MIN MAX` (px), `--duration-size-legend` (show the optional size key)                                 |
| draw only part of a trial        | `--fix-index-range START:END` (1-based, both inclusive; `--animate` and comparisons honor it too)                                                                                                                                                     |
| draw the stimulus                | `--stimulus-image PATH` for one image. `--show-stimulus-image` draws each trial's stimulus image, named in the `image_path` column (`--sample` ships its images). `--image-root DIR --image-pattern '{text_id}.png'` fills `image_path` from a folder |
| smooth the heatmap               | `--heatmap-style smoothed --heatmap-sigma 20` (σ in px; leave it out for an automatic σ)                                                                                                                                                              |
| style the word boxes             | `--word-box-color`, `--word-box-line-opacity`, `--word-box-fill-color`, `--word-box-fill-opacity`. A fill opacity of 0 draws outlines only, and a line opacity of 0 the fill only                                                                     |
| size the figure                  | `--width`, `--height`, `--scale`. For print, `--width-mm MM` or `--width-in IN` with `--dpi N` (default 300)                                                                                                                                          |
| add a title and caption          | `--title`, `--caption`                                                                                                                                                                                                                                |
| write each layer to its own file | `--separable-layers`                                                                                                                                                                                                                                  |
| print the equivalent code        | `--print-code python` (or `cli` / `both`), plus `--print-code-explicit`                                                                                                                                                                               |

Hover fields appear in the order you list them. For a column named `pupil, left`, preserve the comma with `--keep-columns 'pupil, left' --fixation-hover-fields-json '["duration_ms","pupil, left"]'`. Use `--fixation-hover-fields-json '[]'` to clear that selection. The Words layer accepts `--word-hover-fields-json` in the same way.

### Compare two scanpaths

`--compare-participant ID --compare-trial ID` selects the second reading, B. Each ID is its own flag, so a colon in a trial ID needs no escaping: `--compare-participant B --compare-trial 'round:2'`.

```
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
  --style-a fix_color=#D55E00,opacity=0.5 --style-b saccade_style=dash \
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

| Goal                                                       | Flags                                                                                                                                                                                                                                                 |
| ---------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| pick B                                                     | `--compare-participant ID --compare-trial ID`                                                                                                                                                                                                         |
| add scanpaths C and D (up to four in all)                  | `--compare-extra PARTICIPANT:TRIAL`, once for C and again for D, from the loaded dataset; a colon inside the participant is written `\:`. C and D take their colours from `--palette` and keep every fixation unless given their own flags (next row) |
| style, filter or window C and D                            | `--style-c SPEC` / `--style-d SPEC` ([keys below](#style-keys)), `--fixation-flags-c SPEC` (as `--fixation-flag`), `--saccade-classes-c CLASSES`, `--fix-index-range-c START:END`, and the same with `-d`; each needs its `--compare-extra`           |
| name C and D in the legend                                 | `--compare-extra-label LABEL`, C's then D's; an empty one keeps that reading's default name                                                                                                                                                           |
| pick each screen of a multipart trial                      | `--screen ID` (A), `--compare-screen ID` (B), `--compare-extra-screen ID` (C, then D); each defaults to its trial's first screen                                                                                                                      |
| arrange the panels                                         | `--compare-layout {overlay,side-by-side,stacked}` (default `overlay`)                                                                                                                                                                                 |
| choose whose stimulus an overlay draws                     | `--compare-stimulus {both,a,b,c,d}` (default `both`)                                                                                                                                                                                                  |
| name the two scanpaths                                     | `--label-a TEXT --label-b TEXT` (both or neither)                                                                                                                                                                                                     |
| style each scanpath                                        | `--style-a SPEC`, `--style-b SPEC`, `--style-c SPEC`, `--style-d SPEC` ([keys below](#style-keys))                                                                                                                                                    |
| leave out the A/B legend                                   | `--no-compare-legend`                                                                                                                                                                                                                                 |
| give B a separate stimulus image (side by side or stacked) | `--stimulus-image-b PATH`, with `--stimulus-image-size-b WxH` / `--stimulus-image-origin-b X,Y`                                                                                                                                                       |
| take B from another dataset                                | `--compare-words PATH… --compare-fixations PATH…`, plus `--compare-raw-gaze PATH…` and `--compare-dataset-name NAME`                                                                                                                                  |
| map B's columns yourself                                   | `--compare-word-schema JSON`, `--compare-fix-schema JSON`, `--compare-raw-gaze-schema JSON`, as `--word-schema` and its siblings map A's                                                                                                              |
| set the two screen sizes                                   | `--canvas WxH`, `--compare-canvas WxH`                                                                                                                                                                                                                |
| replay both on one clock                                   | add `--animate` (an `.html`, `.gif` or `.mp4` output)                                                                                                                                                                                                 |

`--label-a` / `--label-b` and `--style-a` / `--style-b` apply to the `--animate` replay too.

#### Style keys

`--style-a` to `--style-d` take a comma-separated `KEY=VALUE` list and can be repeated. They are the app's *Scanpath A* to *Scanpath D* rows, `compare_scanpaths`'s `style_a` / `style_b` and `CompareScanpath`'s `style`. A key left out keeps that scanpath's default.

| Key                                    | Value                                                                                       | Left out                                             |
| -------------------------------------- | ------------------------------------------------------------------------------------------- | ---------------------------------------------------- |
| `fix_color`                            | `#RRGGBB`                                                                                   | that scanpath's default                              |
| `saccade_color`                        | `#RRGGBB`                                                                                   | that scanpath's default                              |
| `box_color`                            | `#RRGGBB`, the outline of that scanpath's word boxes                                        | its `fix_color`                                      |
| `box_fill_color`                       | `#RRGGBB`, the boxes' fill                                                                  | `--word-box-fill-color`                              |
| `box_line_opacity`, `box_fill_opacity` | 0–1                                                                                         | `--word-box-line-opacity`, `--word-box-fill-opacity` |
| `raw_gaze_color`                       | `#RRGGBB`, that scanpath's raw-gaze samples                                                 | its `fix_color`                                      |
| `heatmap_colorscale`                   | a Plotly color scale; the range stays shared, and two different scales get a color bar each | `--heatmap-colorscale`                               |
| `saccade_style`                        | `solid`, `dash`, `dot` or `dashdot`                                                         | that scanpath's default                              |
| `saccade_width`                        | px                                                                                          | that scanpath's default                              |
| `marker_size_range`                    | `MIN:MAX`                                                                                   | that scanpath's default                              |
| `opacity`                              | 0–1                                                                                         | that scanpath's default                              |
| `hollow`                               | `on` or `off` (or `true` / `false`)                                                         | that scanpath's default                              |

The `--animate` replay draws one set of word boxes and ignores the per-reading `box_*` keys. It uses each reading’s `raw_gaze_color` for its samples.

#### What a comparison can't combine

- A comparison cannot be combined with `--all-screens` or `--screens`: it is one figure of two trials, each drawn from one screen. B's `--compare-screen` is looked up in B's trial, so it can be a later screen, or a screen of the second dataset.
- **An overlay of two datasets needs matching canvases.** On two different canvases, `--compare-layout overlay` exits with an error, and so does `--animate`, which replays both scanpaths in one coordinate space. Use `--compare-layout side-by-side` or `stacked`, without `--animate`. Two screens of one dataset with different canvases are refused the same way. Nothing is rescaled.
- Without `--compare-canvas`, the second dataset's screen size is estimated from its data, as A's is when neither `--canvas` nor a built-in source gives one. The data rarely spans the whole screen, so give both screen sizes when you know them.
- A second dataset can only be loaded from files. In Python, compare_scanpaths takes B's frames directly, so any dataset you can load can be B.

### Raw gaze

`--raw-gaze PATH…` reads a Raw gaze table, with its columns auto-detected like `--fixations`, and draws the plotted trial's samples under the fixations. With a comparison it covers both scanpaths, each in its scanpath's color. `--compare-raw-gaze PATH…` gives B's samples when B comes from another dataset. With the sample data, `--sample-raw-gaze` draws the recorded samples for the selected reading, and with the example study, `--example-raw-gaze` its generated 500 Hz samples. Add `--animate` to replay timestamped screen positions. The current point disappears during tracking loss unless you pass `--gaze-hold`. `--show-raw-gaze-legend` names the samples in the legend, which they leave out by default. For a trail, use `--gaze-history trail --gaze-trail-ms 250`. For every position reached so far, use `--gaze-history all`. Either history can use `--gaze-fade`.

```
scanpath-studio render --sample -p l37_273 -t l37_273_2_2_2_Adv --screen Paragraph \
  --sample-raw-gaze --raw-gaze-opacity 0.4 -o raw_gaze.html
scanpath-studio render --example -p p01 -t ferry --screen passage \
  --example-raw-gaze --raw-gaze-opacity 0.4 -o example_raw_gaze.html
```

To plot the same reading's pupil area over its recorded clock, use `--x-field timestamp_ms --y-field pupil_area` with `--sample-raw-gaze`.

When `--raw-gaze` is the only input, it is the dataset. `--list-trials` lists its trials, and `render` draws the chosen trial's samples as recorded. Use `--animate` for timestamped samples or choose a static plot to inspect samples recorded without timestamps.

```
scanpath-studio render --raw-gaze gaze_samples.csv --list-trials
scanpath-studio render --raw-gaze gaze_samples.csv -t t3 -o samples.png
```

### Multipart trials and many trials

`render` writes one trial per run. For many figures, use [`export`](#export), which writes the app's **Export** → **Export bundle**.

A multipart trial is the exception. `--all-screens` writes one `__screen-001-<id>` file per screen of the selected trial, and `--screens Title,Paragraph` writes only the screens named, each still numbered by its place in the trial. When your tables have no screen column, `--trial-parts-manifest manifest.json` assigns source rows to screens.

```
scanpath-studio render --words ia.csv --fixations fix.csv --list-parts
scanpath-studio render --words ia.csv --fixations fix.csv \
  -p p1 -t t3 --screen question -o question.svg
scanpath-studio render --words ia.csv --fixations fix.csv \
  -p p1 -t t3 --all-screens --animate --screen-transition recorded \
  -o replay.html
```

### When a column isn't recognized

Column names are auto-detected (EyeLink, Tobii, SMI, Pupil Labs, Gazepoint and snake_case spellings). When one isn't, `render` stops and prints which field it could not find, the names it looked for, the columns your table has, and a mapping to start from. Pass that mapping back as JSON, inline or as a path to a `.json` file, with `--word-schema` (the `--words` table) and/or `--fix-schema` (the `--fixations` table).

```
scanpath-studio render --words ia.csv --fixations fix.csv \
  --word-schema '{"trial": "TRIAL_LABEL", "word_id": "IA_ID", "text": "IA_LABEL",
                  "left": "IA_LEFT", "right": "IA_RIGHT", "top": "IA_TOP", "bottom": "IA_BOTTOM"}' \
  --fix-schema fix_schema.json -o scanpath.html
```

A mapping replaces auto-detection for that table, so it has to name every required field, not only the one that failed. It is the same dict `load_scanpath_data(word_schema=…, fix_schema=…)` takes in Python. A second dataset's tables in a comparison take theirs as `--compare-word-schema`, `--compare-fix-schema` and `--compare-raw-gaze-schema`.

A time column whose header does not name its unit can declare it in the mapping, beside the column: `"duration": "dur", "duration_unit": "s"` reads `dur` as seconds. The units are `ms`, `s`, `us` and `ns`, for `duration`, `timestamp` and `screen_timestamp` (`timestamp` on raw gaze). Without one, the header's unit (`dur [s]`) or milliseconds is used.

## render flags

Every `render` flag, generated from the command's parser, with the defaults and help that `--help` prints. The figure flags are grouped like the [figure options](https://lacclab.github.io/scanpath-studio/dev/api/#figure-options) they set.

### Trial and output

| Option                | Value                 | Default   | Description                                                                                                                                            |
| --------------------- | --------------------- | --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `--settings`          | `FILE`                | —         | Draw the view saved by Share → Settings file or plot_config.json in an export bundle. Explicit flags override the saved view.                          |
| `-p` `--participant`  | `PARTICIPANT`         | —         | Participant ID (default: the first).                                                                                                                   |
| `-t` `--trial`        | `TRIAL`               | —         | Trial ID (default: the participant's first).                                                                                                           |
| `--screen`            | `SCREEN`              | —         | Screen ID within a multipart trial (default: the first screen).                                                                                        |
| `--list-trials`       | switch                | —         | Print every trial with its participant, trial and text IDs, then exit. Pass a trial ID to -t.                                                          |
| `--list-parts`        | switch                | —         | Print the screens of each multipart trial in order, then exit. -p and -t narrow the list.                                                              |
| `--all-screens`       | switch                | —         | Render every screen of the selected trial, one file each. The screen ID goes before the output's extension.                                            |
| `--screens`           | `ID[,ID...]`          | —         | Like `--all-screens`, for only these screens: comma-separated screen IDs, e.g. Title,Paragraph. See `--list-parts`.                                    |
| `--screen-transition` | `instant`, `recorded` | `instant` | With `--all-screens` `--animate`: record no delay between screens (instant) or the recorded one (recorded) in each file's metadata (default: instant). |
| `-o` `--output`       | `PATH`                | —         | Output file. Its extension sets the format: .html, .png, .svg or .pdf, or .gif or .mp4 for an `--animate` replay.                                      |
| `--animate`           | switch                | —         | Create a replay: interactive HTML, a GIF or MP4, or an editable publication project.                                                                   |

### Input

| Option                                                                 | Value                                                                              | Default         | Description                                                                                                                                                                                                                                                                                                                                                         |
| ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------- | --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--sample`                                                             | switch                                                                             | —               | Use the sample data, from OneStop: 2 participants, 12 trials each, every screen of a trial from title to feedback (`--list-trials` shows them; `--screen` picks one). The first use downloads it (about 7 MB).                                                                                                                                                      |
| `--example`                                                            | switch                                                                             | —               | Use the example study: generated readings by 6 fictional readers of 4 short texts (one in Hebrew), each a passage screen and a question screen (`--list-trials` shows them; `--screen` picks one).                                                                                                                                                                  |
| `--authoring`                                                          | `PATH`                                                                             | —               | A draft file from the app's Draw a scanpath screen, or from `scanpath-studio draft`.                                                                                                                                                                                                                                                                                |
| `--words`                                                              | `PATH [PATH ...]`                                                                  | —               | The Words table: CSV, TSV, TXT, TAB, Parquet, Feather, XLSX or XLS, or a .zip of them. Columns are auto-detected from EyeLink, Gazepoint, Tobii, SMI, Pupil Labs and snake_case names. Several paths, or a quoted glob, are stacked into one table.                                                                                                                 |
| `--fixations`                                                          | `PATH [PATH ...]`                                                                  | —               | The Fixations table, in the formats `--words` reads and auto-detected the same way. Several paths, or a quoted glob, are stacked into one table (e.g. one file per participant).                                                                                                                                                                                    |
| `--image-root`                                                         | `DIR`                                                                              | —               | A folder of stimulus images. Each row's image is found with `--image-pattern` and stored in its image_path column. Add `--show-stimulus-image` to draw them. Works with every input, including `--sample` and the public datasets.                                                                                                                                  |
| `--image-pattern`                                                      | `PATTERN`                                                                          | `{text_id}.png` | File name pattern inside `--image-root`, with column placeholders, e.g. '{text_id}.png' or '{participant_id}/{trial_id}.png'.                                                                                                                                                                                                                                       |
| `--trial-parts-manifest`                                               | `PATH`                                                                             | —               | A JSON manifest that assigns source rows to the screens of each trial, in order. Use it with `--words` / `--fixations` when the tables have no screen column.                                                                                                                                                                                                       |
| `--word-schema`                                                        | `JSON`                                                                             | —               | Column mapping for the `--words` table, replacing auto-detection. A JSON object from each field to a column name, or the path of a JSON file holding one, e.g. '{"trial": "TRIAL_INDEX", "word_id": "IA_ID", ...}'. It is the dict api.load_scanpath_data takes. Needed only when a column isn't recognized, and the error then prints a mapping to start from.     |
| `--fix-schema`                                                         | `JSON`                                                                             | —               | Column mapping for the `--fixations` table, replacing auto-detection. A JSON object from each field to a column name, or the path of a JSON file holding one, e.g. '{"trial": "TRIAL_INDEX", "word_id": "IA_ID", ...}'. It is the dict api.load_scanpath_data takes. Needed only when a column isn't recognized, and the error then prints a mapping to start from. |
| `--keep-columns`                                                       | `COLUMN [COLUMN ...]`                                                              | —               | More columns to keep through loading, under the names they have in your files (e.g. a pupil size), from whichever table has them. Without it, loading keeps only the mapped and recognized fields. A kept fixation column can be used by `--color-by`, an axis or a hover. Same as keep_columns= in api.load_scanpath_data.                                         |
| `--potec`                                                              | `DIR`                                                                              | —               | Load the PoTeC corpus (DiLi-Lab/PoTeC) from DIR, downloading the files it needs (~45 MB) on first use. It has 75 participants, with IDs between 0 and 105 (`--list-trials` shows them). A trial is one participant reading one text, named <participant>\_<text> (e.g. 0_b0). The texts are b0–b5 and p0–p5.                                                        |
| `--onestop`                                                            | `DIR`                                                                              | —               | Load the OneStop corpus from DIR. The public variant downloads the reports for the chosen regime and parts from OSF on first use, tens to hundreds of MB each. The lacclab variant reads a local export. Choose with `--onestop-regime`, `--onestop-part` and `--onestop-variant`.                                                                                  |
| `--onestop-regime`                                                     | `ordinary`, `information_seeking`, `repeated`, `information_seeking_repeated`      | `ordinary`      | OneStop reading regime for `--onestop` (default: ordinary).                                                                                                                                                                                                                                                                                                         |
| `--onestop-part`                                                       | `Title`, `Question_Preview`, `Paragraph`, `Questions`, `Answers`, `QA`, `Feedback` | —               | OneStop trial part for `--onestop`. Repeatable (default: Paragraph). With several, each part is a separate trial.                                                                                                                                                                                                                                                   |
| `--onestop-variant`                                                    | `public`, `lacclab`                                                                | `public`        | OneStop source for `--onestop`: public, downloaded from OSF, or lacclab, a local lab-processed export with no download.                                                                                                                                                                                                                                             |
| `--participant-metadata`                                               | `FILE [FILE ...]`                                                                  | —               | A participant metadata table: one row per participant, with a participant ID column and any other fields. Several files, or a glob, are stacked into one table. Its rows are checked against the loaded participants and reported, and its fields are added to the `--list-trials` output.                                                                          |
| `--trial-metadata`                                                     | `FILE [FILE ...]`                                                                  | —               | A trial metadata table: one row per trial, with a trial ID column and any other fields. Several files, or a glob, are stacked into one table. It is checked and reported the same way, and its fields are added to the `--list-trials` output.                                                                                                                      |
| `--trial-metadata-participant-column` `--trial-metadata-reader-column` | `COLUMN`                                                                           | —               | Key the `--trial-metadata` table by participant and trial, with this column as the participant ID. Without it, the table is keyed by trial ID alone, and each row applies to every participant's reading of that trial. This is never guessed from the file.                                                                                                        |
| `--text-metadata`                                                      | `FILE [FILE ...]`                                                                  | —               | A text metadata table: one row per text, with a text ID column and any other fields. Several files, or a glob, are stacked into one table. It is checked and reported the same way, and its fields are added to the `--list-trials` output. It is keyed by text alone, never by participant.                                                                        |

### Fixations

| Option                                                                                          | Value                                                                                  | Default | Description                                                                                                                                                                                                                                                                                                                 |
| ----------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------- | ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--show-fixations` `--no-show-fixations`                                                        | switch                                                                                 | —       | Draw the fixations.                                                                                                                                                                                                                                                                                                         |
| `--no-fixations`                                                                                | switch                                                                                 | —       | Alias for `--no-show-fixations`.                                                                                                                                                                                                                                                                                            |
| `--show-order` `--no-show-order` `--fixation-index` `--no-fixation-index`                       | switch                                                                                 | —       | Number the fixations in reading order.                                                                                                                                                                                                                                                                                      |
| `--no-order`                                                                                    | switch                                                                                 | —       | Alias for `--no-show-order`.                                                                                                                                                                                                                                                                                                |
| `--fixation-snap-to-line` `--no-fixation-snap-to-line` `--snap-fixations` `--no-snap-fixations` | switch                                                                                 | —       | Move each fixation vertically to its word's line, or the nearest line. The snap position sets its height on that line.                                                                                                                                                                                                      |
| `--snap-position` `--fixation-snap-position`                                                    | `LINES`                                                                                | —       | Where on its line a snapped fixation sits, in line heights from the line's middle: 0 centers it, -0.5 is the top edge, 0.5 the bottom edge (default: -0.5). Used with `--snap-fixations`.                                                                                                                                   |
| `--palette`                                                                                     | `{default,print,high-contrast}`                                                        | —       | Color palette (the app's Palette): default (colorblind-safe, Okabe–Ito), print (grayscale, for black-and-white printing) or high-contrast. The app's palette names work too. Each --\*-color flag overrides it.                                                                                                             |
| `--color-by`                                                                                    | `FIELD`                                                                                | —       | Fixations table column to color the fixations by, e.g. duration_ms, or 'line' for each fixation's text line (same as `--color-by-line`). Default: '(uniform)', one color, since marker size already shows duration.                                                                                                         |
| `--fixation-color`                                                                              | `COLOR`                                                                                | —       | Fixation color when `--color-by` is '(uniform)' (default: #0072B2).                                                                                                                                                                                                                                                         |
| `--fixation-symbol`                                                                             | `circle`, `square`, `diamond`, `triangle-up`, `cross`, `x`, `star`, `hexagon`, `heart` | —       | Fixation marker shape. Unlike color, shape survives a grayscale print (default: circle).                                                                                                                                                                                                                                    |
| `--fixation-colorscale`                                                                         | `NAME`                                                                                 | —       | Color scale for `--color-by`, e.g. Viridis (default: Blues).                                                                                                                                                                                                                                                                |
| `--marker-size-range`                                                                           | `MIN MAX`                                                                              | —       | Smallest and largest fixation marker size in px, e.g. 4 12 (default: 8 24). A smaller range suits thumbnails.                                                                                                                                                                                                               |
| `--marker-size-scale`                                                                           | `sqrt`, `linear`, `log`, `relative`                                                    | —       | How duration sets marker size (default: sqrt). sqrt, linear and log map `--marker-duration-range` onto `--marker-size-range`, so a duration gets the same size in every trial, comparison and replay. With sqrt, marker area grows with duration. relative stretches each figure from its shortest to its longest fixation. |
| `--marker-duration-range`                                                                       | `LO HI`                                                                                | —       | The durations in ms that get the smallest and largest marker (default: 50 600). Shorter and longer fixations are clamped to them. Not used by `--marker-size-scale` relative.                                                                                                                                               |
| `--fixation-opacity`                                                                            | `O`                                                                                    | —       | Opacity of fixation markers, 0–1 (default: 0.7).                                                                                                                                                                                                                                                                            |
| `--fixation-outline-width`                                                                      | `PX`                                                                                   | —       | Outline width around each filled fixation marker, 0–5 px; 0 draws none (default: 0.5).                                                                                                                                                                                                                                      |
| `--fixation-outline-color`                                                                      | `COLOR`                                                                                | —       | Color of that outline (default: #111111).                                                                                                                                                                                                                                                                                   |
| `--hollow-fixations` `--no-hollow-fixations`                                                    | switch                                                                                 | —       | Draw the fixations as outlines instead of filled markers.                                                                                                                                                                                                                                                                   |
| `--color-by-line` `--no-color-by-line`                                                          | switch                                                                                 | —       | Color each fixation by the text line it lands on, with the lines found from the word boxes. Overrides `--color-by`. Same as `--color-by` line.                                                                                                                                                                              |
| `--fixation-color-range`                                                                        | `LO HI`                                                                                | —       | Fix the `--color-by` color scale to LO..HI instead of the trial's range, so several figures share one scale.                                                                                                                                                                                                                |
| `--order-font-size`                                                                             | `PX`                                                                                   | —       | Size of the fixation index numbers (default: 10).                                                                                                                                                                                                                                                                           |
| `--order-font-color`                                                                            | `COLOR`                                                                                | —       | Color of the fixation index numbers for a single scanpath (default: #111111).                                                                                                                                                                                                                                               |
| `--order-label-position`                                                                        | `above`, `inside`, `below`                                                             | —       | Where each fixation index number sits on its fixation (default: above).                                                                                                                                                                                                                                                     |
| `--show-fixation-colorbar` `--no-show-fixation-colorbar`                                        | switch                                                                                 | —       | Draw the color bar for numeric fixation colors.                                                                                                                                                                                                                                                                             |
| `--no-fixation-colorbar`                                                                        | switch                                                                                 | —       | Alias for `--no-show-fixation-colorbar`.                                                                                                                                                                                                                                                                                    |
| `--fixation-colorbar-orientation`                                                               | `vertical`, `horizontal`                                                               | —       | Fixation color bar: beside the plot (vertical, default) or below it.                                                                                                                                                                                                                                                        |
| `--fixation-colorbar-tickangle`                                                                 | `DEG`                                                                                  | —       | Fixation color bar: tick-label angle, -90–90 (default: 0).                                                                                                                                                                                                                                                                  |
| `--fixation-colorbar-tickfont-size`                                                             | `PX`                                                                                   | —       | Fixation color bar: tick-label size (default: 12).                                                                                                                                                                                                                                                                          |
| `--fixation-colorbar-thickness`                                                                 | `PX`                                                                                   | —       | Fixation color bar: thickness, 4–40 px (default: 14).                                                                                                                                                                                                                                                                       |
| `--fixation-colorbar-length`                                                                    | `F`                                                                                    | —       | Fixation color bar: length as a share of the plot's side, 0.1–1.0 (default: a third of its height upright, 0.6 of its width lying down).                                                                                                                                                                                    |

### Saccades

| Option                                                                                      | Value                                        | Default | Description                                                                                                                                                                                                                                                                      |
| ------------------------------------------------------------------------------------------- | -------------------------------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--show-saccades` `--no-show-saccades`                                                      | switch                                       | —       | Draw the saccades.                                                                                                                                                                                                                                                               |
| `--no-saccades`                                                                             | switch                                       | —       | Alias for `--no-show-saccades`.                                                                                                                                                                                                                                                  |
| `--show-saccade-arrows` `--no-show-saccade-arrows` `--saccade-arrows` `--no-saccade-arrows` | switch                                       | —       | Draw an arrowhead on each saccade.                                                                                                                                                                                                                                               |
| `--saccade-color`                                                                           | `COLOR`                                      | —       | Saccade line and arrow color, as hex or a CSS name (default: #CC79A7).                                                                                                                                                                                                           |
| `--saccade-style`                                                                           | `solid`, `dash`, `dot`, `dashdot`            | —       | Saccade line dash style (default: solid).                                                                                                                                                                                                                                        |
| `--saccade-width`                                                                           | `PX`                                         | —       | Saccade line width in px, 0.5–10 (default: 2).                                                                                                                                                                                                                                   |
| `--saccade-arrow-size`                                                                      | `PX`                                         | —       | Size of the `--saccade-arrows` arrowheads, 4–40 px (default: 12).                                                                                                                                                                                                                |
| `--saccade-color-mode`                                                                      | `one-color`, `forward-regression`, `by-type` | —       | Color saccades uniformly, by direction, or by reading type.                                                                                                                                                                                                                      |
| `--saccade-color-by-type`                                                                   | switch                                       | —       | Color each saccade by its type: forward, skip, refixation, return sweep or regression (the app's By type).                                                                                                                                                                       |
| `--saccade-color-by-direction`                                                              | switch                                       | —       | Color each saccade as forward or regression (the app's Forward / regression).                                                                                                                                                                                                    |
| `--saccade-type-color` `--saccade-class-colors`                                             | `CLASS=COLOR`                                | —       | Set one saccade type's color, e.g. `--saccade-type-color` regression=#000000. Repeatable. Types: forward, skip, refixation, return_sweep, regression. Implies `--saccade-color-by-type`. With `--saccade-color-by-direction`, it sets the forward and regression colors instead. |
| `--saccade-render-mode`                                                                     | `straight`, `arc`                            | —       | Draw saccades as straight segments or upward arcs.                                                                                                                                                                                                                               |
| `--saccade-arcs`                                                                            | switch                                       | —       | Draw saccades as upward arcs instead of straight lines (the app's Shape: Arc).                                                                                                                                                                                                   |
| `--saccade-source`                                                                          | `derived`, `recorded`                        | —       | Draw each saccade between consecutive fixations (Derived, the default), or the tracker's recorded saccades, from their recorded start to end point, when the fixations carry them (Recorded).                                                                                    |
| `--saccade-opacity`                                                                         | `O`                                          | —       | Opacity of saccade lines and arrows, 0–1 (default: 1).                                                                                                                                                                                                                           |

### Stimulus

| Option                                                  | Value                                           | Default | Description                                                                                                                                                                                                                         |
| ------------------------------------------------------- | ----------------------------------------------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--show-word-labels` `--no-show-word-labels`            | switch                                          | —       | Draw the stimulus text.                                                                                                                                                                                                             |
| `--no-text` `--no-labels`                               | switch                                          | —       | Alias for `--no-show-word-labels`.                                                                                                                                                                                                  |
| `--highlight-column`                                    | `COLUMN`                                        | —       | Boolean Words table column that marks the words to highlight (e.g. is_in_aspan, OneStop's answer span; default: none). `--critical-span-style` sets how they are drawn.                                                             |
| `--critical-span-style`                                 | `mark-text`, `mark-border`, `underline`, `none` | —       | How the `--highlight-column` words are marked: mark-text recolors them, mark-border outlines their boxes, underline underlines each word, none hides the marks (default: mark-text).                                                |
| `--stimulus-image` `--background-image`                 | `PATH`                                          | —       | Draw an image (PNG or JPG) under the scanpath as the stimulus. It is sized to the PNG's pixel size, else to the canvas. Use `--stimulus-image-size` and `--stimulus-image-origin` to place a cropped image in fixation coordinates. |
| `--stimulus-image-size` `--background-image-size`       | `WxH`                                           | —       | Stimulus image size in px, e.g. 1310x991 (default: the PNG's pixel size, else the canvas). Use with `--stimulus-image`.                                                                                                             |
| `--stimulus-image-origin` `--background-image-origin`   | `X,Y`                                           | —       | Top-left corner of the stimulus image in screen px, e.g. 305,44 (default: 0,0). Use with `--stimulus-image` to line a centered crop up with the fixations.                                                                          |
| `--stimulus-image-opacity` `--background-image-opacity` | `O`                                             | —       | Stimulus image opacity, 0.1–1.0 (default: 1.0 = opaque). Lower it so the fixations, saccades and word boxes stand out on a busy image.                                                                                              |
| `--show-stimulus-image` `--no-show-stimulus-image`      | switch                                          | —       | Draw each trial's stimulus image under the scanpath, from the image_path column of its rows, placed at image_x / image_y. `--image-root` fills that column, and `--sample` ships its images. `--stimulus-image` takes precedence.   |
| `--text-color`                                          | `COLOR`                                         | —       | Stimulus text color (default: #000000).                                                                                                                                                                                             |
| `--redact-text` `--no-redact-text`                      | switch                                          | —       | Replace each word with a rounded block in the text color and hide its text in tooltips. Preserves the text layout while concealing the words (the app's Text → Redact).                                                             |
| `--highlight-text-color`                                | `COLOR`                                         | —       | Color of the `--highlight-column` words under `--critical-span-style` mark-text (default: #D55E00).                                                                                                                                 |
| `--span-border-color`                                   | `COLOR`                                         | —       | Box color under `--critical-span-style` mark-border (default: #000000).                                                                                                                                                             |
| `--line-spacing`                                        | `N`                                             | —       | Line spacing, in font sizes: the text's font size is the distance between lines ÷ N (default: 3, a blank line above and below).                                                                                                     |
| `--scale-text-to-boxes` `--no-scale-text-to-boxes`      | switch                                          | —       | Scale the stimulus text to its recorded word boxes. Turn this off to draw it at the base font size.                                                                                                                                 |
| `--font-size` `--base-font-size`                        | `PX`                                            | `16`    | Base figure font size (default: 16).                                                                                                                                                                                                |
| `--font-family`                                         | `NAME`                                          | —       | Font for all figure text (default: the font the data declares for its stimulus, else monospace).                                                                                                                                    |

### Word boxes

| Option                                                            | Value   | Default | Description                                                                                                                         |
| ----------------------------------------------------------------- | ------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `--show-words` `--no-show-words` `--word-boxes` `--no-word-boxes` | switch  | —       | Draw the word boxes.                                                                                                                |
| `--no-words`                                                      | switch  | —       | Alias for `--no-show-words`.                                                                                                        |
| `--word-box-color`                                                | `COLOR` | —       | Word-box outline color (default: #6c757d). In a comparison, each scanpath's boxes are outlined in its color instead.                |
| `--word-box-line-opacity`                                         | `O`     | —       | Word-box outline opacity, 0–1; 0 draws the fill only (default: 1). Below 1 the outline color must be #rrggbb, #rgb or rgb(r, g, b). |
| `--word-box-fill-color`                                           | `COLOR` | —       | Word-box fill color, drawn at `--word-box-fill-opacity`: #rrggbb, #rgb or rgb(r, g, b) (default: #646464).                          |
| `--word-box-fill-opacity`                                         | `O`     | —       | Word-box fill opacity, 0–1; 0 draws outlines only (default: 0.05).                                                                  |

### Heatmap

| Option                                                          | Value                    | Default | Description                                                                                                                                                                        |
| --------------------------------------------------------------- | ------------------------ | ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--show-heatmap` `--no-show-heatmap` `--heatmap` `--no-heatmap` | switch                   | —       | Draw the heatmap.                                                                                                                                                                  |
| `--heatmap-metric`                                              | `COLUMN`                 | —       | What the heatmap colors by (the app's Color → By): the fixation duration column, under your file's name or as duration_ms, or counts for the fixation count. Default: duration_ms. |
| `--heatmap-style`                                               | `word-boxes`, `smoothed` | —       | Heatmap style: word-boxes tints each word box, smoothed blurs the fixations (default: word-boxes).                                                                                 |
| `--heatmap-sigma` `--heatmap-sigma-px`                          | `PX`                     | —       | Blur of `--heatmap-style` smoothed, as a Gaussian σ in px (default: 2% of the data's larger span, at least 8 px).                                                                  |
| `--heatmap-colorscale`                                          | `NAME`                   | —       | Heatmap color scale, e.g. Greens (default: Blues).                                                                                                                                 |
| `--heatmap-norm`                                                | `linear`, `log`          | —       | Heatmap color scaling: linear (default) or log. Log keeps a few words with long dwell times from washing out the rest.                                                             |
| `--heatmap-opacity`                                             | `O`                      | —       | Heatmap opacity, 0.05–1.0 (default: 0.5 for word-boxes, or 0.35 for a trial with no word boxes; 0.45 for smoothed).                                                                |
| `--heatmap-range`                                               | `LO HI`                  | —       | Fix the heatmap's color scale to LO..HI instead of the trial's range.                                                                                                              |
| `--word-heatmap-col`                                            | `COLUMN`                 | —       | With `--heatmap`, for a dataset with no fixations: tint each word box by this numeric Words table column, e.g. gpt2_surprisal, instead of its total fixation duration.             |
| `--word-heatmap-title`                                          | `TEXT`                   | —       | Color-bar title for `--word-heatmap-col` (default: Value).                                                                                                                         |
| `--show-heatmap-colorbar` `--no-show-heatmap-colorbar`          | switch                   | —       | Draw the heatmap color bar.                                                                                                                                                        |
| `--no-heatmap-colorbar`                                         | switch                   | —       | Alias for `--no-show-heatmap-colorbar`.                                                                                                                                            |
| `--heatmap-colorbar-orientation`                                | `vertical`, `horizontal` | —       | Heatmap color bar: beside the plot (vertical, default) or below it.                                                                                                                |
| `--heatmap-colorbar-tickangle`                                  | `DEG`                    | —       | Heatmap color bar: tick-label angle, -90–90 (default: 0).                                                                                                                          |
| `--heatmap-colorbar-tickfont-size`                              | `PX`                     | —       | Heatmap color bar: tick-label size (default: 12).                                                                                                                                  |
| `--heatmap-colorbar-thickness`                                  | `PX`                     | —       | Heatmap color bar: thickness, 4–40 px (default: 14).                                                                                                                               |
| `--heatmap-colorbar-length`                                     | `F`                      | —       | Heatmap color bar: length as a share of the plot's side, 0.1–1.0 (default: a third of its height upright, 0.6 of its width lying down).                                            |

### Raw gaze

| Option                                               | Value             | Default | Description                                                                                                                                                                                                                                                                                                                                                                                                                              |
| ---------------------------------------------------- | ----------------- | ------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--raw-gaze`                                         | `PATH [PATH ...]` | —       | The Raw gaze table to draw under the fixations, in the formats `--fixations` reads and auto-detected the same way. Several paths, or a quoted glob, are stacked into one table. Drawn on static figures and comparisons. With `--animate`, samples with recorded timestamps play on the reading clock. As the only input it is the dataset: its trials are listed and drawn as recorded, and no fixations are detected from the samples. |
| `--show-raw-gaze` `--no-show-raw-gaze`               | switch            | —       | Draw the raw gaze samples supplied with `--raw-gaze`, `--sample-raw-gaze` or `--example-raw-gaze`.                                                                                                                                                                                                                                                                                                                                       |
| `--no-raw-gaze`                                      | switch            | —       | Alias for `--no-show-raw-gaze`.                                                                                                                                                                                                                                                                                                                                                                                                          |
| `--sample-raw-gaze`                                  | switch            | —       | With `--sample`, draw the recorded EyeLink gaze samples for the selected reading.                                                                                                                                                                                                                                                                                                                                                        |
| `--example-raw-gaze`                                 | switch            | —       | With `--example`, draw the generated 500 Hz gaze samples for the selected reading.                                                                                                                                                                                                                                                                                                                                                       |
| `--raw-gaze-schema`                                  | `JSON`            | —       | Column mapping for the `--raw-gaze` table, replacing auto-detection, in the form `--fix-schema` takes. Needed only when a column isn't recognized.                                                                                                                                                                                                                                                                                       |
| `--raw-gaze-color`                                   | `COLOR`           | —       | Raw gaze sample color (default: #888888). In a comparison, each scanpath's samples are drawn in its color instead.                                                                                                                                                                                                                                                                                                                       |
| `--raw-gaze-marker-size`                             | `PX`              | —       | Raw gaze sample size, 1–12 px (default: 4).                                                                                                                                                                                                                                                                                                                                                                                              |
| `--raw-gaze-opacity`                                 | `O`               | —       | Raw gaze sample opacity, 0.1–1.0 (default: 0.6).                                                                                                                                                                                                                                                                                                                                                                                         |
| `--show-raw-gaze-legend` `--no-show-raw-gaze-legend` | switch            | —       | Name the raw gaze samples in the legend (default: off).                                                                                                                                                                                                                                                                                                                                                                                  |

### Filters & highlights

| Option                               | Value       | Default | Description                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| ------------------------------------ | ----------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--fix-index-range`                  | `START:END` | —       | Draw only fixations START to END, counting from 1, both included, e.g. `--fix-index-range` 1:40. `--animate` then replays only that range. A saved comparison keeps B’s own window. In a new comparison this range also applies to B unless you set `--compare-fix-index-range`.                                                                                                                                                             |
| `--fixation-flag` `--fixation-flags` | `SPEC`      | —       | Highlight or hide one kind of fixation, like the app's Filters & highlights. Repeatable. SPEC is CATEGORY=MODE[,threshold_ms=N][,symbol=S][,color=#RRGGBB]. CATEGORY is short, long, oob (outside every word box) or blink. MODE is off, highlight or hide. threshold_ms applies to short and long only. hide removes the fixations from the figure only; measures and exports keep them. E.g. `--fixation-flag` short=hide,threshold_ms=80. |
| `--saccade-classes`                  | `CLASSES`   | —       | Draw only these saccade types, comma-separated, e.g. `--saccade-classes` regression,return_sweep. Types: forward, skip, refixation, return_sweep, regression, other (off the text). A hidden type loses its line and its arrow. Use none to hide every type. Default: all.                                                                                                                                                                   |

### Screen & framing

| Option                                     | Value   | Default | Description                                                                                                                                                                          |
| ------------------------------------------ | ------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `--canvas`                                 | `WxH`   | —       | Screen size in px, e.g. 2560x1440 (default: the dataset's own screen size for `--sample`, `--example`, `--potec`, `--onestop` and `--authoring`, otherwise estimated from the data). |
| `--background-color`                       | `COLOR` | —       | Plot background color (default: #ffffff).                                                                                                                                            |
| `--show-plot-frame` `--no-show-plot-frame` | switch  | —       | Draw the border around the plot area.                                                                                                                                                |
| `--no-plot-frame`                          | switch  | —       | Alias for `--no-show-plot-frame`.                                                                                                                                                    |
| `--plot-frame-color`                       | `COLOR` | —       | Color of the border around the plot area (default: #000000).                                                                                                                         |
| `--fit-to-monitor` `--no-fit-to-monitor`   | switch  | —       | Frame the plot on the full screen. Turn this off to crop to the data.                                                                                                                |
| `--crop-to-data` `--no-full-monitor`       | switch  | —       | Alias for `--no-fit-to-monitor`.                                                                                                                                                     |
| `--crop-margin`                            | `PX`    | —       | The margin around the data, in screen px, when cropping to it (default: 5% of the data's extent, at least 20 px). Implies `--crop-to-data`.                                          |

### Axes

| Option                                                                                          | Value   | Default | Description                                                                                                                                                                                                                   |
| ----------------------------------------------------------------------------------------------- | ------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--show-coordinate-grid` `--no-show-coordinate-grid` `--coordinate-grid` `--no-coordinate-grid` | switch  | —       | Draw a grid in screen pixels over the scanpath.                                                                                                                                                                               |
| `--coordinate-grid-spacing`                                                                     | `PX`    | —       | The grid's major spacing in px. Implies `--coordinate-grid`. Leave it out for an automatic spacing of 1, 2 or 5 × 10ⁿ px.                                                                                                     |
| `--coordinate-grid-font-size`                                                                   | `PX`    | —       | Size of the coordinate grid's labels, 6–36 px (default: 18).                                                                                                                                                                  |
| `--x-field`                                                                                     | `FIELD` | —       | Horizontal axis of the static chart (default: x). Choose a numeric fixation field, @elapsed_seconds from the first recorded fixation, or a raw sample field such as timestamp_ms, sample_index, pupil_area or pupil_diameter. |
| `--y-field`                                                                                     | `FIELD` | —       | Vertical axis of the static chart (default: y). Takes the same fields as `--x-field`.                                                                                                                                         |
| `--reverse-x-axis` `--no-reverse-x-axis` `--reverse-x` `--no-reverse-x`                         | switch  | —       | Reverse the horizontal axis of a static chart.                                                                                                                                                                                |
| `--reverse-y-axis` `--no-reverse-y-axis` `--reverse-y` `--no-reverse-y`                         | switch  | —       | Reverse the vertical axis of a static chart.                                                                                                                                                                                  |

### Title & labels

| Option                                                      | Value                  | Default | Description                                                                                                                                                                                                                                  |
| ----------------------------------------------------------- | ---------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--illustration`                                            | switch                 | —       | Apply the app's Illustration design: fixations snapped to their lines, arced saccades, one color for each, and no word boxes, heatmap, fixation index, arrows or raw gaze (kept when the data has no fixations). A flag you give still wins. |
| `--illustration-label`                                      | `auto`, `show`, `hide` | `auto`  | The Illustration label: auto adds it when the figure changes what the data shows (e.g. snapped fixations or arced saccades), show always adds it, and hide leaves it out (default: auto).                                                    |
| `--illustration-text`                                       | `TEXT`                 | —       | The Illustration label's text (default: "Illustration · <reasons>").                                                                                                                                                                         |
| `--title`                                                   | `TEXT`                 | —       | A title on the figure. The figure grows to fit it, so the plot keeps its size.                                                                                                                                                               |
| `--caption`                                                 | `TEXT`                 | —       | A caption on the figure.                                                                                                                                                                                                                     |
| `--title-size` `--title-font-size`                          | `PX`                   | —       | Size of the title's text, 8–48 px (default: 20).                                                                                                                                                                                             |
| `--caption-size` `--caption-font-size`                      | `PX`                   | —       | Size of the caption's text, 6–36 px (default: 13).                                                                                                                                                                                           |
| `--caption-color`                                           | `COLOR`                | —       | Color of the `--caption` text (default: #555555).                                                                                                                                                                                            |
| `--show-credit` `--no-show-credit` `--credit` `--no-credit` | switch                 | —       | Draw a small 'Made with Scanpath Studio' line below the plot.                                                                                                                                                                                |

### Hover fields

| Option                         | Value    | Default | Description                                                                                                                 |
| ------------------------------ | -------- | ------- | --------------------------------------------------------------------------------------------------------------------------- |
| `--word-hover-fields`          | `FIELDS` | —       | Comma-separated word columns to show on hover, in order.                                                                    |
| `--word-hover-fields-json`     | `JSON`   | —       | Ordered JSON array of word column names. Use this for names containing commas, or pass '[]' to leave the tooltip empty.     |
| `--fixation-hover-fields`      | `FIELDS` | —       | Comma-separated fixation columns to show on hover, in order.                                                                |
| `--fixation-hover-fields-json` | `JSON`   | —       | Ordered JSON array of fixation column names. Use this for names containing commas, or pass '[]' to leave the tooltip empty. |
| `--word-hover-measure`         | `FIELD`  | —       | The reading measure a word's hover shows (default: total_fixation_duration_ms; '' for none).                                |

### Legends

| Option                                                 | Value  | Default | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ------------------------------------------------------ | ------ | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--show-highlight-legend` `--no-show-highlight-legend` | switch | —       | Draw the legend naming the highlighted words.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `--no-highlight-legend`                                | switch | —       | Alias for `--no-show-highlight-legend`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `--show-color-legend` `--no-show-color-legend`         | switch | —       | Draw the legend for categorical fixation colors and highlighted fixations.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `--no-color-legend`                                    | switch | —       | Alias for `--no-show-color-legend`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| `--saccade-type-legend` `--no-saccade-type-legend`     | switch | —       | Draw the Saccade types legend when saccades are colored by reading type.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| `--legend` `--legend-layout`                           | `SPEC` | —       | Place one legend. Repeatable. SPEC is KIND=POSITION[,ARRANGEMENT][,SIZE]. KIND is compare (Compare (A/B)), saccades (Saccade types), colors (Fixation colors), size-key (Fixation sizes) or highlight (Text highlight). POSITION is auto, or SPOT-outside or SPOT-inside, with SPOT one of top-left, top-center, top-right, left, right, bottom-left, bottom-center, bottom-right. Outside grows the figure, and left and right run down the side. ARRANGEMENT is stacked or side-by-side, and SIZE the text size in px. E.g. `--legend` saccades=right-outside,stacked,14. Each legend's switch still decides whether it is drawn. |
| `--duration-size-legend` `--no-duration-size-legend`   | switch | —       | Draw reference circles labeled in milliseconds for the sqrt, linear or log fixation size scale.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |

### Animate

| Option                                   | Value                     | Default | Description                                                                                                                   |
| ---------------------------------------- | ------------------------- | ------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `--playback-speed`                       | `X`                       | `1.0`   | Animation speed multiplier for `--animate` (default: 1.0 = real time).                                                        |
| `--autoplay` `--no-autoplay`             | switch                    | —       | Start the replay when its HTML file opens.                                                                                    |
| `--gaze-history`                         | `current`, `trail`, `all` | —       | Raw gaze during replay: current point, timed trail, or all samples so far.                                                    |
| `--gaze-trail-ms`                        | `MS`                      | —       | Length of the raw gaze trail in milliseconds of recording time.                                                               |
| `--gaze-hold` `--no-gaze-hold`           | switch                    | —       | Hold the last current gaze point through missing samples.                                                                     |
| `--gaze-fade` `--no-gaze-fade`           | switch                    | —       | Fade older raw gaze samples in a trail or full history.                                                                       |
| `--grow-fixations` `--no-grow-fixations` | switch                    | —       | With `--animate`: the current fixation starts small and reaches its full size when its duration has passed.                   |
| `--fade-fixations` `--no-fade-fixations` | switch                    | —       | With `--animate`: draw the fixations before the current one, their numbers and the saccades faded.                            |
| `--grow-start`                           | `SHARE`                   | —       | With `--grow-fixations`: the share of its full size a fixation starts at, 0.05–1 (default: 0.15).                             |
| `--fade-opacity`                         | `SHARE`                   | —       | With `--fade-fixations`: the share of its opacity what has faded keeps, 0–1 (default: 0.3).                                   |
| `--anim-grid-step-ms`                    | `MS`                      | —       | With `--animate`: one frame per MS of reading time (default: 100). A smaller step is smoother and makes a larger file.        |
| `--anim-max-frames`                      | `N`                       | —       | With `--animate`: at most N frames (default: 360). A trial too long for that many at `--anim-grid-step-ms` gets a wider step. |

### Size and export

| Option                  | Value                   | Default | Description                                                                                                                                                                                                                                                       |
| ----------------------- | ----------------------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--width`               | `PX`                    | —       | Image width in px for PNG, SVG and PDF (default: the figure's size). Use with `--height` for fixed-size thumbnails.                                                                                                                                               |
| `--height`              | `PX`                    | —       | Image height in px for PNG, SVG and PDF (default: the figure's size).                                                                                                                                                                                             |
| `--scale`               | `X`                     | —       | Render scale: the pixel-density multiplier for PNG, SVG and PDF (default: 2), and the size of a GIF or MP4 against the screen (default: 1).                                                                                                                       |
| `--width-mm`            | `MM`                    | —       | Width in mm for a PNG or a publication project.                                                                                                                                                                                                                   |
| `--width-in`            | `IN`                    | —       | Width in inches for a PNG or a publication project.                                                                                                                                                                                                               |
| `--proof-width-mm`      | `MM`                    | —       | Total manuscript width of a side-by-side or stacked comparison SVG in mm.                                                                                                                                                                                         |
| `--dpi`                 | `N`                     | —       | Resolution of `--width-mm` / `--width-in` (default: 300).                                                                                                                                                                                                         |
| `--compact-png`         | switch                  | —       | Compress a .png output, and its `--separable-layers`, losslessly: the same pixels and metadata in a smaller file, for a little more time.                                                                                                                         |
| `--frame-cap`           | `N`                     | —       | Render a .gif or .mp4 replay from at most N images, for a faster render; the clip lasts as long.                                                                                                                                                                  |
| `--separable-layers`    | switch                  | —       | Also write one file per layer (word boxes, fixations, saccades, heatmap, labels, stimulus image) to a `&lt;output&gt;_layers/` folder, to restyle each in Illustrator or Inkscape. The layers line up when stacked. Static image output only: .svg, .pdf or .png. |
| `--print-code`          | `python`, `cli`, `both` | —       | Print the Python or CLI code that reproduces this figure (python, cli or both), then render as usual. The code sets only the options that differ from the defaults.                                                                                               |
| `--print-code-explicit` | switch                  | —       | With `--print-code`: write every figure option, including the ones at their defaults.                                                                                                                                                                             |

### Compare

| Option                                                                      | Value                                | Default     | Description                                                                                                                                                                                                                                                                                                                                                                    |
| --------------------------------------------------------------------------- | ------------------------------------ | ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `--compare-participant`                                                     | `ID`                                 | —           | The second scanpath, B: its participant ID, paired with `--compare-trial`. B comes from the loaded dataset unless `--compare-words` / `--compare-fixations` load a second one.                                                                                                                                                                                                 |
| `--compare-trial`                                                           | `ID`                                 | —           | B's trial ID, paired with `--compare-participant`.                                                                                                                                                                                                                                                                                                                             |
| `--compare-screen`                                                          | `SCREEN_ID`                          | —           | B's screen in a multipart trial, looked up in B's trial (default: its first screen). `--screen` picks A's. Each scanpath is drawn from one screen.                                                                                                                                                                                                                             |
| `--compare-extra`                                                           | `PARTICIPANT:TRIAL`                  | —           | A third scanpath, C, from the loaded dataset, as PARTICIPANT:TRIAL (a colon inside the participant written :); repeat it for a fourth, D. Needs `--compare-participant`/`--compare-trial`. Every layout and `--animate` draw it.                                                                                                                                               |
| `--compare-extra-screen`                                                    | `SCREEN_ID`                          | —           | C's screen in a multipart trial, then D's, in `--compare-extra`'s order; an empty one, or none, keeps that reading's first screen.                                                                                                                                                                                                                                             |
| `--compare-extra-label`                                                     | `LABEL`                              | —           | C's name in the legend, then D's, in `--compare-extra`'s order; an empty one, or none, keeps that reading's default name.                                                                                                                                                                                                                                                      |
| `--compare-layout` `--layout`                                               | `overlay`, `side-by-side`, `stacked` | `overlay`   | How A and B are arranged (default: overlay). Across two datasets, an overlay with a screen-position axis (x or y) needs canvases of the same size; other `--x-field`/`--y-field` charts overlay on any. On those axes, different canvases are refused, so use side-by-side or stacked for them. Matching canvases that a dataset did not record still overlay, with a warning. |
| `--compare-stimulus`                                                        | `both`, `a`, `b`, `c`, `d`           | `both`      | On an overlay, whose word boxes and text to draw (default: both). Two datasets' word boxes line up only when the text is the same. A two-scanpath replay shows B's text for 'b' and A's text for 'a' or 'both'.                                                                                                                                                                |
| `--label-a`                                                                 | `TEXT`                               | —           | Name of scanpath A in the legend and tooltips. Requires a comparison (`--compare-participant`/`--compare-trial`) and `--label-b`.                                                                                                                                                                                                                                              |
| `--label-b`                                                                 | `TEXT`                               | —           | Name of scanpath B in the legend and tooltips. Requires `--label-a`.                                                                                                                                                                                                                                                                                                           |
| `--show-legend` `--no-show-legend` `--compare-legend` `--no-compare-legend` | switch                               | —           | Draw the legend naming scanpaths A and B in a comparison or replay.                                                                                                                                                                                                                                                                                                            |
| `--style-a`                                                                 | `SPEC`                               | —           | Style for scanpath A, repeatable: KEY=VALUE[,...]. Colors (#RRGGBB): fix_color, saccade_color, box_color (word-box outline; default fix_color), box_fill_color (default `--word-box-fill-color`), raw_gaze_color (default fix_color). Also heatmap_colorscale (default `--heatmap-colorscale`, on the shared range), saccade_style (solid                                      |
| `--style-b`                                                                 | `SPEC`                               | —           | Style for scanpath B, repeatable: KEY=VALUE[,...]. Colors (#RRGGBB): fix_color, saccade_color, box_color (word-box outline; default fix_color), box_fill_color (default `--word-box-fill-color`), raw_gaze_color (default fix_color). Also heatmap_colorscale (default `--heatmap-colorscale`, on the shared range), saccade_style (solid                                      |
| `--style-c`                                                                 | `SPEC`                               | —           | Style for scanpath C, repeatable: KEY=VALUE[,...]. Colors (#RRGGBB): fix_color, saccade_color, box_color (word-box outline; default fix_color), box_fill_color (default `--word-box-fill-color`), raw_gaze_color (default fix_color). Also heatmap_colorscale (default `--heatmap-colorscale`, on the shared range), saccade_style (solid                                      |
| `--style-d`                                                                 | `SPEC`                               | —           | Style for scanpath D, repeatable: KEY=VALUE[,...]. Colors (#RRGGBB): fix_color, saccade_color, box_color (word-box outline; default fix_color), box_fill_color (default `--word-box-fill-color`), raw_gaze_color (default fix_color). Also heatmap_colorscale (default `--heatmap-colorscale`, on the shared range), saccade_style (solid                                      |
| `--compare-fixation-flag` `--fixation-flags-b`                              | `SPEC`                               | —           | Filters & highlights for scanpath B only. Repeatable. Same SPEC as `--fixation-flag`, e.g. `--compare-fixation-flag` short=hide,threshold_ms=80. Replaces `--fixation-flag` for B.                                                                                                                                                                                             |
| `--compare-saccade-classes`                                                 | `CLASSES`                            | —           | The saccade types scanpath B draws, comma-separated, named as in `--saccade-classes`. Replaces `--saccade-classes` for B. Not with `--animate`, which draws every type.                                                                                                                                                                                                        |
| `--compare-fix-index-range` `--fix-index-range-b`                           | \`START:END                          | all\`       | —                                                                                                                                                                                                                                                                                                                                                                              |
| `--fixation-flags-c`                                                        | `SPEC`                               | —           | Filters & highlights for scanpath C only. Repeatable. Same SPEC as `--fixation-flag`. Replaces `--fixation-flag` for C. Needs a scanpath C (`--compare-extra`).                                                                                                                                                                                                                |
| `--saccade-classes-c`                                                       | `CLASSES`                            | —           | The saccade types scanpath C draws, comma-separated, named as in `--saccade-classes`. Replaces `--saccade-classes` for C. Not with `--animate`. Needs a scanpath C (`--compare-extra`).                                                                                                                                                                                        |
| `--fix-index-range-c`                                                       | `START:END`                          | —           | Draw only fixations START to END of scanpath C, counting from 1, both included. Without it, every fixation of C is drawn, whatever window A and B have; with `--settings`, its saved window. 'all' draws every fixation of C.                                                                                                                                                  |
| `--fixation-flags-d`                                                        | `SPEC`                               | —           | Filters & highlights for scanpath D only. Repeatable. Same SPEC as `--fixation-flag`. Replaces `--fixation-flag` for D. Needs a scanpath D (`--compare-extra`).                                                                                                                                                                                                                |
| `--saccade-classes-d`                                                       | `CLASSES`                            | —           | The saccade types scanpath D draws, comma-separated, named as in `--saccade-classes`. Replaces `--saccade-classes` for D. Not with `--animate`. Needs a scanpath D (`--compare-extra`).                                                                                                                                                                                        |
| `--fix-index-range-d`                                                       | `START:END`                          | —           | Draw only fixations START to END of scanpath D, counting from 1, both included. Without it, every fixation of D is drawn, whatever window A and B have; with `--settings`, its saved window. 'all' draws every fixation of D.                                                                                                                                                  |
| `--stimulus-image-b` `--background-image-b`                                 | `PATH`                               | —           | Scanpath B's stimulus image, for a side-by-side or stacked comparison across two datasets, where each panel draws its image. Sized and placed like `--stimulus-image`.                                                                                                                                                                                                         |
| `--stimulus-image-size-b` `--background-image-size-b`                       | `WxH`                                | —           | Size of `--stimulus-image-b` in px (default: the PNG's pixel size, else `--compare-canvas`, else `--canvas`).                                                                                                                                                                                                                                                                  |
| `--stimulus-image-origin-b` `--background-image-origin-b`                   | `X,Y`                                | —           | Top-left corner of `--stimulus-image-b` in B's screen px (default: 0,0).                                                                                                                                                                                                                                                                                                       |
| `--compare-words`                                                           | `PATH [PATH ...]`                    | —           | The Words table for a second dataset, B's. Same formats and globbing as `--words`.                                                                                                                                                                                                                                                                                             |
| `--compare-fixations`                                                       | `PATH [PATH ...]`                    | —           | The Fixations table for a second dataset, B's. Same formats and globbing as `--fixations`.                                                                                                                                                                                                                                                                                     |
| `--compare-raw-gaze`                                                        | `PATH [PATH ...]`                    | —           | The Raw gaze table for the second dataset, drawn under B's scanpath. Same formats as `--raw-gaze`. Alone, it is a samples-only second dataset; with no second dataset, `--raw-gaze` already covers both scanpaths.                                                                                                                                                             |
| `--compare-word-schema`                                                     | `JSON`                               | —           | Column mapping for the `--compare-words` table, replacing auto-detection. Same form as `--word-schema`.                                                                                                                                                                                                                                                                        |
| `--compare-fix-schema`                                                      | `JSON`                               | —           | Column mapping for the `--compare-fixations` table, replacing auto-detection. Same form as `--fix-schema`.                                                                                                                                                                                                                                                                     |
| `--compare-raw-gaze-schema`                                                 | `JSON`                               | —           | Column mapping for the `--compare-raw-gaze` table, replacing auto-detection. Same form as `--raw-gaze-schema`.                                                                                                                                                                                                                                                                 |
| `--compare-dataset-name`                                                    | `NAME`                               | `Dataset B` | Name of the second dataset, used in the trace names (default: 'Dataset B').                                                                                                                                                                                                                                                                                                    |
| `--compare-canvas` `--canvas-b`                                             | `WxH`                                | —           | The second dataset's screen size in px, e.g. 1680x1050. Estimated from its data when left out. An overlay, or `--animate` with both scanpaths, checks it against `--canvas`.                                                                                                                                                                                                   |

## export

`export` writes many trials' figures and tables into one ZIP: the bundle the app's **Export** → **Export bundle** builds from the same choices, with an `index.csv` of every file, a `README.md` and the citation. In Python, use export_bundle.

```
scanpath-studio export --sample -o bundle.zip --formats html \
  --tables fixations,word-measures --combine-trials -p l7_183 --screens Paragraph
scanpath-studio export --example -o example.zip --formats html --screens passage
scanpath-studio export --words ia.csv --fixations fix.csv -o bundle.zip \
  --trial-metadata trials.csv --path-pattern '{trials.condition}/{trial_id}/{artifact}.{ext}' \
  --heatmap
```

Every trial goes in unless `-p` (one participant's trials), `-p` with `-t` (one trial) or `--text` (one text's readings) narrows it. The figures take the figure flags [`render`](#render-flags) takes, spelled the same. HTML figures need nothing else; PNG, SVG, PDF and TIFF need Chrome, Chromium or Edge. A figure that fails is listed in `index.csv`, the rest of the bundle is written, and the command exits with an error that names it.

**Options**

| Option               | Value                    | Default   | Description                                                                                                  |
| -------------------- | ------------------------ | --------- | ------------------------------------------------------------------------------------------------------------ |
| `-o` `--output`      | `PATH`                   | required  | The .zip to write.                                                                                           |
| `--formats`          | `LIST`                   | `png,svg` | The figure formats, comma-separated: png, tiff, svg, pdf, html, or none (default: png,svg).                  |
| `--tables`           | `LIST`                   | —         | The tables, comma-separated: fixations, raw-gaze, word-measures (default: none).                             |
| `--table-format`     | `csv`, `parquet`, `both` | `csv`     | The tables' file format (default: csv).                                                                      |
| `--combine-trials`   | switch                   | —         | Write each table once under aggregate/, every trial in it, instead of one file per trial.                    |
| `--separable-layers` | switch                   | —         | Also write each figure's layers as separate files under layers/.                                             |
| `--no-settings-file` | switch                   | —         | Leave out each figure's settings file, plot_config.json.                                                     |
| `--annotations`      | `FILE`                   | —         | An annotations.json (or CSV) of favorites, tags and notes to write into the bundle, for the exported trials. |

**Trials (every trial by default; the app's Trials to include)**

| Option               | Value         | Default | Description                                                                           |
| -------------------- | ------------- | ------- | ------------------------------------------------------------------------------------- |
| `-p` `--participant` | `PARTICIPANT` | —       | Only this participant's trials.                                                       |
| `-t` `--trial`       | `TRIAL`       | —       | Only this trial of the participant -p names.                                          |
| `--text`             | `TEXT`        | —       | Only the readings of this text.                                                       |
| `--screens`          | `LIST`        | —       | Only these screens of a multipart trial, comma-separated screen IDs (e.g. Paragraph). |

**File names, title and caption**

| Option              | Value             | Default                                                   | Description                                                                                                                                                                |
| ------------------- | ----------------- | --------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--path-pattern`    | `PATH_PATTERN`    | `per_trial/{participant_id}__{trial_id}/{artifact}.{ext}` | Where each file goes in the ZIP, with {artifact}.{ext} and the trial's fields (default: per_trial/{participant_id}\_\_{trial_id}/{artifact}.{ext}).                        |
| `--title-pattern`   | `TITLE_PATTERN`   | \`\`                                                      | A title drawn on each figure, e.g. '{participant_id} · {trial_id}'.                                                                                                        |
| `--caption-pattern` | `CAPTION_PATTERN` | \`\`                                                      | A caption, likewise.                                                                                                                                                       |
| `--dataset-name`    | `DATASET_NAME`    | —                                                         | What {dataset_name} stands for, and the dataset README.md names (default: with `--sample`, 'Sample data', which also cites its corpus; with `--example`, 'Example study'). |

**Image files**

| Option                  | Value              | Default | Description                                                                                   |
| ----------------------- | ------------------ | ------- | --------------------------------------------------------------------------------------------- |
| `--png-scale`           | `1`, `2`, `3`, `4` | `2`     | The PNG and TIFF scale factor, 1 to 4 (default: 2).                                           |
| `--width-mm`            | `MM`               | —       | Size every figure to this print width, in place of `--png-scale`.                             |
| `--dpi`                 | `N`                | `300`   | The PNG and TIFF resolution at `--width-mm` (default: 300).                                   |
| `--compact-png`         | switch             | —       | Compress PNG files losslessly: smaller files, a slower build.                                 |
| `--html-self-contained` | switch             | —       | Embed the plotting library in each HTML figure, so it opens offline (about 4.8 MB more each). |

**Input (the sample data, the example study or your own tables, as for render)**

| Option                                                                 | Value                 | Default         | Description                                                                                                                                                                                                                                                                                                                                                                                                                              |
| ---------------------------------------------------------------------- | --------------------- | --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--sample`                                                             | switch                | —               | Use the sample data.                                                                                                                                                                                                                                                                                                                                                                                                                     |
| `--example`                                                            | switch                | —               | Use the example study: generated readings by 6 fictional readers of 4 short texts (one in Hebrew), each a passage screen and a question screen.                                                                                                                                                                                                                                                                                          |
| `--words`                                                              | `PATH [PATH ...]`     | —               | The Words table(s), as for render.                                                                                                                                                                                                                                                                                                                                                                                                       |
| `--fixations`                                                          | `PATH [PATH ...]`     | —               | The Fixations table(s), as for render.                                                                                                                                                                                                                                                                                                                                                                                                   |
| `--word-schema`                                                        | `JSON`                | —               | Column mapping for the `--words` table, replacing auto-detection. A JSON object from each field to a column name, or the path of a JSON file holding one, e.g. '{"trial": "TRIAL_INDEX", "word_id": "IA_ID", ...}'. It is the dict api.load_scanpath_data takes. Needed only when a column isn't recognized, and the error then prints a mapping to start from.                                                                          |
| `--fix-schema`                                                         | `JSON`                | —               | Column mapping for the `--fixations` table, replacing auto-detection. A JSON object from each field to a column name, or the path of a JSON file holding one, e.g. '{"trial": "TRIAL_INDEX", "word_id": "IA_ID", ...}'. It is the dict api.load_scanpath_data takes. Needed only when a column isn't recognized, and the error then prints a mapping to start from.                                                                      |
| `--keep-columns`                                                       | `COLUMN [COLUMN ...]` | —               | More columns to keep through loading, under the names they have in your files (e.g. a pupil size), from whichever table has them. Without it, loading keeps only the mapped and recognized fields. A kept fixation column can be used by `--color-by`, an axis or a hover. Same as keep_columns= in api.load_scanpath_data.                                                                                                              |
| `--participant-metadata`                                               | `FILE [FILE ...]`     | —               | A participant metadata table, one row per participant, written under metadata/. Its fields can be named in the patterns, as {participants.FIELD}.                                                                                                                                                                                                                                                                                        |
| `--participant-metadata-fields`                                        | `LIST`                | —               | The `--participant-metadata` fields to write, comma-separated (default: all of them; '' for none).                                                                                                                                                                                                                                                                                                                                       |
| `--trial-metadata`                                                     | `FILE [FILE ...]`     | —               | A trial metadata table, one row per trial, written under metadata/. Its fields can be named in the patterns, as {trials.FIELD}.                                                                                                                                                                                                                                                                                                          |
| `--trial-metadata-fields`                                              | `LIST`                | —               | The `--trial-metadata` fields to write, comma-separated (default: all of them; '' for none).                                                                                                                                                                                                                                                                                                                                             |
| `--text-metadata`                                                      | `FILE [FILE ...]`     | —               | A text metadata table, one row per text, written under metadata/. Its fields can be named in the patterns, as {texts.FIELD}.                                                                                                                                                                                                                                                                                                             |
| `--text-metadata-fields`                                               | `LIST`                | —               | The `--text-metadata` fields to write, comma-separated (default: all of them; '' for none).                                                                                                                                                                                                                                                                                                                                              |
| `--trial-metadata-participant-column` `--trial-metadata-reader-column` | `COLUMN`              | —               | Key the `--trial-metadata` table by participant and trial, with this column as the participant ID, as for render.                                                                                                                                                                                                                                                                                                                        |
| `--image-root`                                                         | `DIR`                 | —               | A folder of stimulus images. Each row's image is found with `--image-pattern` and stored in its image_path column. Add `--show-stimulus-image` to draw them. Works with every input, including `--sample` and the public datasets.                                                                                                                                                                                                       |
| `--image-pattern`                                                      | `PATTERN`             | `{text_id}.png` | File name pattern inside `--image-root`, with column placeholders, e.g. '{text_id}.png' or '{participant_id}/{trial_id}.png'.                                                                                                                                                                                                                                                                                                            |
| `--canvas`                                                             | `WxH`                 | —               | Screen size in px, e.g. 2560x1440 (default: the dataset's own screen size for `--sample`, `--example`, `--potec`, `--onestop` and `--authoring`, otherwise estimated from the data).                                                                                                                                                                                                                                                     |
| `--raw-gaze`                                                           | `PATH [PATH ...]`     | —               | The Raw gaze table to draw under the fixations, in the formats `--fixations` reads and auto-detected the same way. Several paths, or a quoted glob, are stacked into one table. Drawn on static figures and comparisons. With `--animate`, samples with recorded timestamps play on the reading clock. As the only input it is the dataset: its trials are listed and drawn as recorded, and no fixations are detected from the samples. |
| `--sample-raw-gaze`                                                    | switch                | —               | With `--sample`, draw the recorded EyeLink gaze samples for the selected reading.                                                                                                                                                                                                                                                                                                                                                        |
| `--example-raw-gaze`                                                   | switch                | —               | With `--example`, draw the generated 500 Hz gaze samples for the selected reading.                                                                                                                                                                                                                                                                                                                                                       |
| `--raw-gaze-schema`                                                    | `JSON`                | —               | Column mapping for the `--raw-gaze` table, replacing auto-detection, in the form `--fix-schema` takes. Needed only when a column isn't recognized.                                                                                                                                                                                                                                                                                       |
| `--font-size` `--base-font-size`                                       | `PX`                  | `16`            | Base figure font size (default: 16).                                                                                                                                                                                                                                                                                                                                                                                                     |
| `--font-family`                                                        | `NAME`                | —               | Font for all figure text (default: the font the data declares for its stimulus, else monospace).                                                                                                                                                                                                                                                                                                                                         |

## corpus

`corpus` renders a styled corpus figure from a tidy CSV you already have, as plot_corpus_figure does. For `--kind profile` the CSV needs `word_id` and `value` columns.

```
scanpath-studio corpus --input profile.csv --kind profile --output profile.svg
```

To draw an overview CSV, pass its grouping column with `--series-col`. For example, this draws participant means and their observed ranges from a summary whose ID column is named `reader`.

```
scanpath-studio corpus --input overview.csv --kind overview --series-col reader \
  --measure-label "Total fixation duration (ms)" -o overview.html
```

| Option              | Value                                               | Default   | Description                                                                                                                                                                                                                                  |
| ------------------- | --------------------------------------------------- | --------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--input`           | `PATH`                                              | required  | The CSV. profile reads word_id and the value column, plus optional lo and hi; distribution reads the value column; difference reads word_id and diff. Overview reads the group column (`--series-col`), the mean (`--value-col`), lo and hi. |
| `--kind`            | `overview`, `profile`, `distribution`, `difference` | required  | A corpus overview, per-word profile, distribution or difference profile.                                                                                                                                                                     |
| `-o` `--output`     | `PATH`                                              | required  | Output file: .html, .png, .svg or .pdf.                                                                                                                                                                                                      |
| `--measure-label`   | `MEASURE_LABEL`                                     | `Value`   | Axis and legend label for the value (default: Value).                                                                                                                                                                                        |
| `--series-col`      | `SERIES_COL`                                        | `series`  | Group ID for an overview, or column naming the overlaid series (default: series).                                                                                                                                                            |
| `--value-col`       | `VALUE_COL`                                         | `value`   | The value column (default: value).                                                                                                                                                                                                           |
| `--percent`         | switch                                              | —         | Show overview values and bounds stored as proportions (0–1) as percentages.                                                                                                                                                                  |
| `--primary-color`   | `PRIMARY_COLOR`                                     | —         | First series color (overview: #0072B2, other figures: #1f77b4).                                                                                                                                                                              |
| `--secondary-color` | `SECONDARY_COLOR`                                   | `#e45756` | Second series color (default: #e45756).                                                                                                                                                                                                      |

## recipe

Recreate an **Overview**, **Cohort profile** or **Difference word profile** CSV from its downloaded JSON recipe and source tables. Recipes include the original column mappings. If raw gaze supplied the text IDs used by a metadata filter, pass its files with `--raw-gaze`. The command identifies any missing metadata or annotation input and verifies the regenerated CSV against the checksum in the recipe when available.

```
scanpath-studio recipe profile.recipe.json --words words.csv --fixations fixations.csv -o profile.csv
scanpath-studio recipe profile.recipe.json --example -o profile.csv
```

**Positional arguments**

| Option | Value         | Default  | Description                                      |
| ------ | ------------- | -------- | ------------------------------------------------ |
|        | `RECIPE.json` | required | Analysis recipe downloaded from Corpus Analysis. |

**Options**

| Option                   | Value                       | Default  | Description                                                                                                                                                                                                                                                                                                                                                         |
| ------------------------ | --------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--sample`               | switch                      | —        | Use the sample data.                                                                                                                                                                                                                                                                                                                                                |
| `--example`              | switch                      | —        | Use the example study.                                                                                                                                                                                                                                                                                                                                              |
| `--words`                | `WORDS [WORDS ...]`         | —        | Original Words table(s).                                                                                                                                                                                                                                                                                                                                            |
| `--fixations`            | `FIXATIONS [FIXATIONS ...]` | —        | Original Fixations table(s).                                                                                                                                                                                                                                                                                                                                        |
| `--raw-gaze`             | `RAW_GAZE [RAW_GAZE ...]`   | —        | Original raw gaze table(s) when a text metadata filter uses their IDs.                                                                                                                                                                                                                                                                                              |
| `--trial-parts-manifest` | `TRIAL_PARTS_MANIFEST`      | —        | Multipart trial manifest used at import.                                                                                                                                                                                                                                                                                                                            |
| `--word-schema`          | `JSON`                      | —        | Column mapping for the `--words` table, replacing auto-detection. A JSON object from each field to a column name, or the path of a JSON file holding one, e.g. '{"trial": "TRIAL_INDEX", "word_id": "IA_ID", ...}'. It is the dict api.load_scanpath_data takes. Needed only when a column isn't recognized, and the error then prints a mapping to start from.     |
| `--fix-schema`           | `JSON`                      | —        | Column mapping for the `--fixations` table, replacing auto-detection. A JSON object from each field to a column name, or the path of a JSON file holding one, e.g. '{"trial": "TRIAL_INDEX", "word_id": "IA_ID", ...}'. It is the dict api.load_scanpath_data takes. Needed only when a column isn't recognized, and the error then prints a mapping to start from. |
| `--keep-columns`         | `COLUMN [COLUMN ...]`       | —        | More columns to keep through loading, under the names they have in your files (e.g. a pupil size), from whichever table has them. Without it, loading keeps only the mapped and recognized fields. A kept fixation column can be used by `--color-by`, an axis or a hover. Same as keep_columns= in api.load_scanpath_data.                                         |
| `--participant-metadata` | `PARTICIPANT_METADATA`      | —        | The participant metadata table used by the recipe's filters.                                                                                                                                                                                                                                                                                                        |
| `--trial-metadata`       | `TRIAL_METADATA`            | —        | The trial metadata table used by the recipe's filters.                                                                                                                                                                                                                                                                                                              |
| `--text-metadata`        | `TEXT_METADATA`             | —        | The text metadata table used by the recipe's filters.                                                                                                                                                                                                                                                                                                               |
| `--annotations`          | `ANNOTATIONS`               | —        | Annotations JSON used for favorites or tag filters.                                                                                                                                                                                                                                                                                                                 |
| `-o` `--output`          | `OUTPUT`                    | required | Where to write the reproduced CSV.                                                                                                                                                                                                                                                                                                                                  |

## draft

Write an [Example study](https://lacclab.github.io/scanpath-studio/dev/guides/loading-data/index.md) reading as a drawing draft: its passage in the study's own lines and its fixations, the JSON the app's **Draw a scanpath** editor saves. Edit it, render it with `render --authoring`, or open it in the app with **Load a saved draft**.

```
scanpath-studio draft --example p02 bees -o bees.json
scanpath-studio render --authoring bees.json -o bees.png
```

| Option          | Value               | Default  | Description                                                                                 |
| --------------- | ------------------- | -------- | ------------------------------------------------------------------------------------------- |
| `--example`     | `PARTICIPANT TRIAL` | required | The Example study reading: a reader p01 to p06 and a text (ferry, bees, maps or fisherman). |
| `-o` `--output` | `FILE`              | —        | Write the draft to FILE instead of printing it.                                             |

## add

`add` adds your tables to the app's dataset list, as **Add dataset** does, without opening the app. Run `scanpath-studio` afterwards and the app opens on the new dataset. If the app is already open, reload its browser tab right away: changes you make in it before the reload are not saved. It works for an app on your own computer, not a hosted one.

```
scanpath-studio add "Pilot 3" --words ia.csv --fixations fixations.csv --canvas 1920x1080
scanpath-studio add "Pilot 3" --fixations fixations_v2.csv --replace
```

A name that is already saved is an error unless you pass `--replace`, which swaps the dataset's tables and keeps its annotations, metadata tables, share links, description and recording setup (unless you give a new description or `--canvas`). Without `--canvas`, the app uses a screen the data records, or estimates one from the extent of the data. In Python, use add_dataset.

Like **Add dataset**, `add` saves a compressed copy of your files with the dataset, so **Edit dataset** can read them again under another mapping. The copy takes space in the cache folder and never leaves the app: exports, Share links and setup files never include it. A dataset added with `--trial-parts-manifest` keeps no copy.

**Positional arguments**

| Option | Value  | Default  | Description                      |
| ------ | ------ | -------- | -------------------------------- |
|        | `NAME` | required | The name the dataset list shows. |

**Options**

| Option                   | Value                 | Default | Description                                                                                                                                                                                                                                                                                                                                                         |
| ------------------------ | --------------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--words`                | `PATH [PATH ...]`     | —       | Words table(s), as for render.                                                                                                                                                                                                                                                                                                                                      |
| `--fixations`            | `PATH [PATH ...]`     | —       | Fixations table(s), as for render.                                                                                                                                                                                                                                                                                                                                  |
| `--raw-gaze`             | `PATH [PATH ...]`     | —       | The Raw gaze table, as for render.                                                                                                                                                                                                                                                                                                                                  |
| `--raw-gaze-schema`      | `JSON`                | —       | Column mapping for the `--raw-gaze` table, replacing auto-detection, in the form `--fix-schema` takes.                                                                                                                                                                                                                                                              |
| `--trial-parts-manifest` | `PATH`                | —       | JSON manifest assigning source rows to ordered screens. The dataset then keeps no copy of its files.                                                                                                                                                                                                                                                                |
| `--canvas`               | `WxH`                 | —       | The recording's screen in px, e.g. 1920x1080. Without it, a screen the data records is used, else one estimated from the extent of the data; with `--replace`, the saved dataset's setup is kept.                                                                                                                                                                   |
| `--description`          | `TEXT`                | —       | The sentence the Data Management page shows under its name.                                                                                                                                                                                                                                                                                                         |
| `--replace`              | switch                | —       | Replace the tables of the saved dataset with this name, keeping its annotations, metadata tables, share links, and its description and recording setup unless `--description` or `--canvas` gives new ones. Without it, a name already saved is an error.                                                                                                           |
| `--no-select`            | switch                | —       | Add it to the list without opening the app on it next time.                                                                                                                                                                                                                                                                                                         |
| `--word-schema`          | `JSON`                | —       | Column mapping for the `--words` table, replacing auto-detection. A JSON object from each field to a column name, or the path of a JSON file holding one, e.g. '{"trial": "TRIAL_INDEX", "word_id": "IA_ID", ...}'. It is the dict api.load_scanpath_data takes. Needed only when a column isn't recognized, and the error then prints a mapping to start from.     |
| `--fix-schema`           | `JSON`                | —       | Column mapping for the `--fixations` table, replacing auto-detection. A JSON object from each field to a column name, or the path of a JSON file holding one, e.g. '{"trial": "TRIAL_INDEX", "word_id": "IA_ID", ...}'. It is the dict api.load_scanpath_data takes. Needed only when a column isn't recognized, and the error then prints a mapping to start from. |
| `--keep-columns`         | `COLUMN [COLUMN ...]` | —       | More columns to keep through loading, under the names they have in your files (e.g. a pupil size), from whichever table has them. Without it, loading keeps only the mapped and recognized fields. A kept fixation column can be used by `--color-by`, an axis or a hover. Same as keep_columns= in api.load_scanpath_data.                                         |

## remove

`remove` takes a dataset you added, in the app or with `add`, off the app's dataset list. Its annotations, metadata tables and description go with it, as its **Remove** on the **Data Management** page does. Built-in and public datasets can't be removed. If the app last had it open, it next opens on its default dataset.

```
scanpath-studio remove "Pilot 3"
scanpath-studio remove "Pilot 3" --missing-ok   # no error if it isn't there
```

In Python, use remove_dataset.

**Positional arguments**

| Option | Value  | Default  | Description                                             |
| ------ | ------ | -------- | ------------------------------------------------------- |
|        | `NAME` | required | The name the dataset list shows (case does not matter). |

**Options**

| Option         | Value  | Default | Description                                                          |
| -------------- | ------ | ------- | -------------------------------------------------------------------- |
| `--missing-ok` | switch | —       | Exit quietly when no dataset has the name, instead of with an error. |

## open

`open` opens the app on a dataset you added, or one the app has itself (the sample data, a public corpus), at one reading, with the figure set by the same flags [`render`](#render-flags) takes. If the app is running on this computer, the link opens in your browser. Otherwise `open` starts the app and opens the link once it is up. `--print` prints the link instead.

```
scanpath-studio open "Pilot 3" -p p07 -t t12
scanpath-studio open "Pilot 3" -p p07 -t t12 --heatmap --saccade-style dash --print
```

The link is the one **Share** → **Link** writes for the same view. Settings it leaves out keep the values the app has. It names the dataset, so a dataset you added opens only where it was added. A link carries no file: `render`'s input, output and `--stimulus-image` flags are refused, and `--show-stimulus-image` draws the dataset's own pages. `--match FIELD` opens the **Comparisons** tab on that match field, in Full: a column as the dataset names it, or `same_text` / `same_participant`; `--match-view overlay` opens it with every match on one figure. In Python, use app_link.

**Positional arguments**

| Option | Value  | Default  | Description                           |
| ------ | ------ | -------- | ------------------------------------- |
|        | `NAME` | required | The dataset's name in the app's list. |

**Options**

| Option               | Value             | Default | Description                                                                                                                          |
| -------------------- | ----------------- | ------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `-p` `--participant` | `PARTICIPANT`     | —       | Participant ID.                                                                                                                      |
| `-t` `--trial`       | `TRIAL`           | —       | Trial ID (without it, the participant's first trial).                                                                                |
| `--screen`           | `SCREEN`          | —       | Screen ID within a trial recorded over several screens.                                                                              |
| `--animate`          | switch            | —       | Open the replay of the reading.                                                                                                      |
| `--match`            | `FIELD`           | —       | Open the Comparisons subtab with this Match field: a column as the dataset names it, or same_text / same_participant. Opens in Full. |
| `--match-view`       | `grid`, `overlay` | —       | The Comparisons subtab's View for `--match`: one panel per match (grid, the default) or every match on one figure (overlay).         |
| `--port`             | `PORT`            | `8501`  | The port the app listens on, or is started on (default: 8501).                                                                       |
| `--print`            | switch            | —       | Print the link and exit, without opening or starting anything.                                                                       |

## annotations

`annotations` reads and writes the favorites, tags and notes on a dataset: one you added, or a built-in or public one such as `"Sample data"`. `export` writes the same `annotations.json` as **Data Management → Annotations → Export**, or a CSV table with one row per annotated reading. `import` reads either: a CSV needs `participant_id` and `trial_id`, optionally `screen_id`, and any of `favorite`, `tags` (separated by `;`, so a tag can't contain one in a CSV) and `note`. Importing adds a reading's tags to the ones it has, and a favorite or note in the file replaces its own; a blank stays as it was. This differs from the app's **Import**, which keeps or swaps a reading's whole entry. `--replace` makes the dataset's annotations exactly the file's, and is refused when none of the file's readings is in the dataset. Readings the dataset does not have are listed and left out; on a public corpus or a hand-drawn sample, which are not loaded to check, every reading in the file is saved. If the app is open, reload its browser tab to see the new ones.

```
scanpath-studio annotations import "Pilot 3" qc_flags.csv
scanpath-studio annotations export "Pilot 3" -o annotations.json
```

In Python, use write_annotations and read_annotations.

### annotations export

**Positional arguments**

| Option | Value  | Default  | Description                                             |
| ------ | ------ | -------- | ------------------------------------------------------- |
|        | `NAME` | required | The name the dataset list shows (case does not matter). |

**Options**

| Option          | Value  | Default  | Description                       |
| --------------- | ------ | -------- | --------------------------------- |
| `-o` `--output` | `FILE` | required | The file to write, .json or .csv. |

### annotations import

**Positional arguments**

| Option | Value  | Default  | Description                                             |
| ------ | ------ | -------- | ------------------------------------------------------- |
|        | `NAME` | required | The name the dataset list shows (case does not matter). |
|        | `FILE` | required | The .json or .csv file to read.                         |

**Options**

| Option      | Value  | Default | Description                                                                                                                                                                                              |
| ----------- | ------ | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--replace` | switch | —       | Make the dataset's annotations exactly the file's, instead of adding the file's to them. Refused when none of the file's readings is in the dataset, so a file made for another dataset deletes nothing. |

## cache

A local or desktop run saves your session on your computer, so a refresh or a restart resumes where you left off. It saves uploaded datasets, with a compressed copy of the files a dataset was added from where it keeps one ([which keep one](https://lacclab.github.io/scanpath-studio/dev/guides/loading-data/#manage-datasets)), column mappings, view settings, saved designs, metadata tables and annotations. `cache` shows what is stored and can delete it.

```
scanpath-studio cache            # datasets, rows, size, folder, last written
scanpath-studio cache --path     # just the folder
scanpath-studio cache --json     # the same status as JSON
scanpath-studio cache --clear    # delete the recovery cache
```

| Option    | Value  | Default | Description                      |
| --------- | ------ | ------- | -------------------------------- |
| `--path`  | switch | —       | Print the cache folder and exit. |
| `--json`  | switch | —       | Print the status as JSON.        |
| `--clear` | switch | —       | Delete the recovery cache.       |

Open **Data Management → Saved work → Your session** to see the same information. A running app writes a new copy at its next change, so clear the cache with the app closed.

| To                                       | Use                            |
| ---------------------------------------- | ------------------------------ |
| turn caching off for one launch          | `scanpath-studio --no-persist` |
| turn it off wherever the variable is set | `SCANPATH_STUDIO_PERSIST=0`    |
| move the folder                          | `SCANPATH_STUDIO_STATE_DIR`    |

Hosted deployments do not cache by default.

## version

`version` says which build this is and how it was installed. `--check` also asks GitHub whether a newer release is out and says how to update your install. Only `--check` uses the network.

```
scanpath-studio version           # the build, and how it was installed
scanpath-studio version --check   # …and whether a newer release is out
```

| Option      | Value     | Default | Description                                                           |
| ----------- | --------- | ------- | --------------------------------------------------------------------- |
| `--check`   | switch    | —       | Ask GitHub for the latest release and say how to update this install. |
| `--timeout` | `SECONDS` | `5.0`   | How long to wait for GitHub, in seconds (default: 5).                 |

Between releases the version names the build: `0.35.0.post3+g8f18219` is three commits after 0.35.0, at commit `8f18219`. In a local install or the desktop app, open **Help → About & citation → App details → :material:update: Check for updates**. In Python, call check_for_updates.

## cite

`cite` prints how to cite Scanpath Studio. `--corpus` adds the citation of the public corpus you used.

```
scanpath-studio cite                           # BibTeX
scanpath-studio cite --format apa --corpus onestop
scanpath-studio cite --format credit           # one sentence for a figure caption
```

| Option     | Value                                        | Default  | Description                                                                                                               |
| ---------- | -------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------- |
| `--format` | `bibtex`, `apa`, `ris`, `csl-json`, `credit` | `bibtex` | Bibtex (default), apa, ris (Zotero, Mendeley, EndNote), csl-json, or credit: one sentence to paste into a figure caption. |
| `--corpus` | `onestop`, `potec`                           | —        | Add this public corpus's citation after the software's.                                                                   |

You don't have to add the citation to your files by hand: every figure `render` writes carries it in its file metadata. The same entries are cite in Python.

## Environment variables

These change how an installed or self-hosted copy behaves. Set them before starting the app, for example `SCANPATH_STUDIO_PERSIST=0 scanpath-studio`. An on/off variable reads `1`, `true`, `yes` or `on` as on and `0`, `false`, `no` or `off` as off, in any case; the same spellings work for a link's on/off params and for `hollow` in `--style-a` / `--style-b`.

| Variable                       | What it does                                                                                                                            |
| ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------- |
| `SCANPATH_STUDIO_PERSIST`      | `0` turns off the on-device recovery cache ([cache](#cache))                                                                            |
| `SCANPATH_STUDIO_STATE_DIR`    | moves the recovery cache's folder                                                                                                       |
| `SCANPATH_STUDIO_DOWNLOAD_DIR` | the folder public corpora download into, unless one is chosen on the Data page; the sample data always downloads here                   |
| `SCANPATH_STUDIO_DATA_HOME`    | the per-user data folder an installed copy uses                                                                                         |
| `SCANPATH_LOCAL_FS`            | `1` keeps the folder controls on when the app is served on a network, `0` turns them off everywhere ([Launch the app](#launch-the-app)) |
| `SCANPATH_DATA_ROOT`           | keeps every folder path inside this one                                                                                                 |
| `SCANPATH_OPEN_EMPTY`          | `1` starts a session with no dataset open, as an installed copy does; `0` opens the default dataset, as the online app does             |
| `SCANPATH_PUBLIC_DATASETS`     | `0` hides the Public datasets source                                                                                                    |
| `SCANPATH_MAX_UPLOAD_MB`       | a lower per-file upload limit, in MB                                                                                                    |
| `SCANPATH_ZIP_MAX_MEMBER_GB`   | the largest file a zip may unpack to (default 32)                                                                                       |
| `SCANPATH_ZIP_MAX_TOTAL_GB`    | the most a whole zip may unpack to (default 64)                                                                                         |
| `SCANPATH_ZIP_MAX_RATIO`       | how far a large zip may expand before it is refused (default 200×)                                                                      |
