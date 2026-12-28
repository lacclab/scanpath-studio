# What's new

## In development

### Added

- A Words table can say how high on the screen each line of text stood, in a `stimulus_baseline_px` column, and the text is drawn there; OneStop declares it, so its exported Words tables have the column too.
- Record the text and background colors of the stimulus with a dataset, under Recording setup → Colors when you add or edit it, and its figures open in them. The form also says when to use stimulus images instead.
- The sample data has a QA screen that shows each question together with its answers, as the reader met them, beside the separate Questions and Answers screens; a combined_screen column marks it in the tables, and Corpus Analysis and the dataset counts leave it out, since its fixations are on those two screens too.
- The sample data has two more OneStop readers on six more paragraphs (36 readings in all), one shown the question before the paragraph and one not; an installed copy downloads the new sample data (about 13 MB) the next time it opens it.
- A Words table can say where the middle of each word's letters was, in a `stimulus_center_px` column, and the word is drawn there; OneStop declares it, so its exported Words tables have the column too.
- Drawing editor: words can be moved and their boxes resized, by dragging them in Select & move or by their edges in the table (`word_boxes` in `build_authored_scanpath` and in draft files and links, which older versions cannot read).
- Download Python and command-line scripts with the data to redraw any Corpus Analysis chart, including per-trial trends.

### Changed

- An app served online now counts a zip by its unzipped size: past the server's upload limit it is refused with a message instead of crashing the app, and past 25 MB it asks before loading.
- The Python package's code is now sorted into folders. `import scanpath_studio as sps` and the command line work as before, but a script that imports an inner module needs the new place in that line (`from scanpath_studio.figures.export import ExportOptions`, or simply `sps.ExportOptions`). That includes code copied earlier from Share → Code for the synthetic trial, or for a comparison with a dataset recorded on another screen: copy it again. The app no longer writes such imports.
- On a server with its own upload limit, such as the online demo, the limit now covers all the files of a dataset together instead of each file.
- The dataset library names the paper of each public dataset beside it, such as OneStop (Berzak et al., 2025), and lists the sample data as Sample data, without "recorded gaze".
- Draw this reading and the drawing editor's starting point now use the paragraph readings of the sample data, in the lines the reader saw; in Python it is `sample_reading_draft` (was `example_reading_draft`) and on the command line `scanpath-studio draft --sample PARTICIPANT TRIAL` (was `--example`).
- Moving to an Answers or QA screen of the sample data shows it on the experiment's original image, with the letters a) to d) beside the answers; the Stimulus menu switches back to the drawn text.
- Drawing editor: the dataset name and Save are under the title, Undo and Redo are above the canvas, and a trial's participant, name, text ID and condition are beside its text instead of behind a button, each with a help text.
- Drawing editor: one pair of tables beside the canvas, which can be hidden, edits every fixation's order, position and duration and the edges of every word's box; the table and fields below the canvas are gone. Positions set on the canvas are whole pixels; one typed in a table can have a decimal.
- Drawing editor: a fixation counts towards the word it lies on and changes word as you move it, until you assign it to another word from that word's right-click menu (this was the "target word", which stayed behind when the fixation moved).
- A width or height given to `save_figure`, `save_figure_layers` or `render` now enlarges the whole figure, text, markers and lines included, and writes an image of exactly that size; before, only positions grew and the file was twice as large. They can no longer be combined with a print width.
- Clearer names in Python, on the command line, in links and in tables. **Figure options:** `show_words` is now `show_word_boxes`, `show_word_labels` is `show_text`, `show_order` is `show_fixation_index`, `order_font_size`, `order_font_color` and `order_label_position` are `fixation_index_font_size`, `fixation_index_font_color` and `fixation_index_position`, `critical_span_style` and `span_border_color` are `highlight_style` and `highlight_border_color`, `background_image` and its size, origin and opacity are `stimulus_image…`, `heatmap_range` is `heatmap_color_range`, `word_heatmap_col` and `word_heatmap_title` are `heatmap_column` and `heatmap_title`, `saccade_classes` and `saccade_class_colors` are `saccade_types` and `saccade_type_colors`, `saccade_type_legend` and `duration_size_legend` start with `show_`, and `fix_index_range` is `fixation_index_range`. **Style keys** in `style_a` to `style_d`: `fix_color`, `opacity`, `hollow` and `box_…` are `fixation_color`, `fixation_opacity`, `hollow_fixations` and `word_box_…`. **Functions and their arguments:** `fix_schema` is `fixation_schema`, `list_parts` is `list_screens`, `trial_parts_manifest` is `trial_screens_manifest`, `render_parent_trial` is `render_trial_screens`, `texts_table` is `list_texts`, and in `ExportOptions` `print_width_mm`, `print_dpi` and `compact_pngs` are `width_mm`, `dpi` and `compact_png`. **Columns:** `first_fixation_ms` is `first_fixation_duration_ms`, `skip_flag` is `first_pass_skip_flag` and `number_of_regressions_in` is `regression_in_count`. Python scripts, and scripts that read these columns, need the new names; the error for an old figure option gives the new one. Settings files, saved designs, stored datasets, links and command-line flags with the old names still work.

### Removed

- The built-in Example study is gone: the online app opens the sample data and an installed copy opens with no dataset, a link that opens or compares with the Example study says it is no longer part of the app, settings files and annotations saved on it no longer find their dataset, and `load_example_data`, `load_example_raw_gaze`, `--example`, `--example-raw-gaze` and `--compare-example` no longer exist.

### Fixed

- Near a blink (Filters & highlights) now catches the fixations beside a blink, not only the blink row itself, and works with a Data Viewer fixation report: its CURRENT_FIX_BLINK_AROUND column is recognized, and the import screen keeps blink columns unless you remove them. Excluding blink-adjacent fixations and the saccade table use the same rule, which keeps the two eyes apart, so their numbers can change for a table with blinks.
- OneStop's text, in the sample data and in the public dataset, is drawn at the height where the experiment showed it, instead of up to 8 px above.
- On a dark background, legends, axis labels, color bar labels and a replay's time are drawn in a light color, unless you chose a color for them.
- Reset and the preset tiles go back to the dataset's own font, text size and screen instead of the app's defaults.
- The Custom tile and your saved presets no longer draw a dataset on another one's screen size, and Custom carries over only the font, text size and colors you changed yourself.
- OneStop's QA part loads each word of the question once, with its reading measures, instead of twice.
- Lists of a text's screens (the Dataset library, Corpus Analysis and bulk export) follow the reading order also when some of its readers skipped a screen.
- OneStop's words, in the sample data and in the public dataset, are drawn exactly where the experiment showed them from left to right, instead of up to 1 px to the side (a few px next to a double space or a line-end hyphen).
- Drawing editor: dragging a fixation always moves it, also after a pause or while the change before is still being saved, and quick clicks no longer lose one another's change; a handle beside the selected fixation now sets its duration, instead of holding the marker and dragging.
- A PNG saved at a print width is never one pixel narrower than it should be.

## Release v0.54.0

### Feature highlights

**Right-click for what you can do there.** Right-click a fixation or word in the figure to copy its values, flag it or change its style, or to replay from a fixation. Saccades, empty space, trials, presets, Compare rows and Corpus Analysis charts have menus too.

**Annotate single fixations and words.** Flag or tag one from its right-click menu, or pick several with Cmd/Ctrl+click and choose **Annotate**. Mark them in the figure and its exports from Filters & highlights (fixations) and Stimulus → Word highlights (words). Data Management → Annotations lists them and exports them as CSV.

**Compare groups, datasets and texts.** In Corpus Analysis → Groups, **Overlaid word profiles** draws two groups along the same text, and Edit groups → **Compare with datasets** sets one dataset beside another. Texts → **Text characteristics** charts the texts themselves. **Chart layout** sets a chart's size, fonts, titles and axes.

**Import more kinds of tables.** Add R data files and text files without column names, and reuse another dataset's column mapping. The import points out codes for missing values, repeated rows and time columns in different units.

**Go from a view to code.** Share → Code can write the code that opens the app on the view you see, and Export bundle → **Code for this bundle** writes the code that exports the same figures and tables. Share links are much shorter, and the ones you already sent still open.

**Replays keep to the recorded times.** When fixations have no recorded start time, the app now asks before it replays them at estimated times.

### Added

- The screen view's axis limits can be set by hand (Figure → Screen & framing → Axis range), instead of the whole screen or the crop to the data, on every surface: `x_range` / `y_range` in a link, a settings file and Python, `--x-range` / `--y-range` on the command line.
- The replay can keep only the last few fixations before the current one (Playback settings → Fixation trail), with their numbers and saccades, on every surface: `trail_fixations` / `trail_length` in a link, a settings file and Python, `--trail-fixations` / `--trail-length` on the command line.
- Corpus Analysis charts have a Chart layout (height, font and text color, chart and axis titles with the y title beside the axis or above the plot, ticks, axis ranges or a word window, legend placement, dot and range-line sizes), saved in the analysis recipe so `scanpath-studio recipe --figure`, `scanpath-studio corpus --recipe` and `api.plot_analysis_recipe` redraw the chart; `plot_corpus_figure` and `scanpath-studio corpus` take the same options.
- Groups → Overlaid word profiles draws both groups' word profiles along one text with their spread bands, and its recipe replays the table; split groups can be given their own names (Group A name, Group B name), which charts, tables and recipes use.
- Charts in the Scanpath View take your own axis titles (or none), a vertical title above the plot, a tick step and suffix and a fixed axis range, and every figure takes an axis and legend text color, in the app, links, settings files, `render` and the API.
- Trial metadata can now match a participant and a trial together in the app. Leaving the participant column blank still applies the row to everyone with that trial ID.
- Recordings with both eyes keep both: **Eye** in the trial filter panel reads one eye's fixations and samples of the dataset in every view, numbered from 1 again (`eye=` in a link, `--eye` on `render`, `export`, `analyze` and `open`, `eye=` on `load_scanpath_data` and `load_raw_gaze`, and `choose_eye`). SMI BeGaze's `Eye L/R` column is read as the eye, and a reading's two eyes no longer look like merged trials.
- With no Participant ID mapped, loading several Fixations or Raw gaze files that hold the same trial now says that they are read as one participant, and how to take each file's participant from its name (as Gazepoint exports need).
- A Raw gaze table exported as an EyeLink sample report maps its gaze coordinates on its own: the binocular average when it has values, otherwise the recorded eye. Detection also stops proposing a column for a second field when another field names it exactly, so the participant label is no longer taken as word text.
- When adding or editing a dataset, you can copy another dataset's column mapping while keeping your recording setup and other settings.
- In Corpus Analysis, choose the observed range or one standard deviation around each mean in the Texts and Participants overviews.
- Share → Code and the CLI read IDs from the file names of a compared dataset too: `--compare-derive` / `--compare-derive-split` (and their `-c` / `-d` forms for C and D), and Share → Code writes the compared dataset's rules instead of a note to recreate its columns.
- The Python loaders (`load_scanpath_data`, `load_raw_gaze`, `propose_schema`, `add_dataset`) take `derive=` and the CLI takes `--derive` and `--derive-split`, to make columns such as a participant ID from file names, as the import screen's Extract IDs from file names or columns does; Share → Code now writes these rules for the dataset it loads, instead of asking you to recreate the columns, and a Corpus Analysis recipe of a dataset added with them replays them.
- Character boxes can be merged into word boxes in code: merge_character_boxes=True on load_scanpath_data and add_dataset, --merge-character-boxes on the CLI, and Share → Code writes it for a dataset added with the merge.
- Python and the command line read a setup file saved with Download setup file: setup_file= on load_scanpath_data, load_raw_gaze and add_dataset, and --setup-file, load your tables with its mapping, column derivation, extra fields, character-box merge and screen.
- Corpus Analysis's Chart layout sets the chart's width and can draw both axes as lines with outside ticks (`--width`, `--axis-lines`, `axis_lines=`).
- Corpus Analysis → Texts → Measure vs feature has a Chart layout panel (size, fonts, titles, ticks, axis ranges, dot size and opacity, trend line width), and its recipe redraws the table and the chart with `scanpath-studio recipe`, `plot_analysis_recipe` and `scanpath-studio corpus --kind feature`.
- Measure vs feature offers Word length (letters) on any dataset whose Words table has the words' text: each word's letters in any script, without punctuation or digits (a number is left out); its recipe replays the same counts.
- Share links, `scanpath-studio open` and `app_link` now keep the trial summary's shown fields (`trial_summary_fields=`) and the Comparisons grid's columns (`match_columns=`), so a link reopens the page exactly as it was laid out.
- Data Management's Texts table shows each text's mean word length and the mean of every numeric word feature the words bring, with a Screen picker that counts one screen (such as the passage alone); scanpath-studio texts and api.texts_table write the same table.
- Corpus Analysis → Groups can compare datasets: add other datasets under Edit groups → Compare with datasets, and the groups split by the new Dataset field. Each added dataset can be filtered on its own (participants, texts, trial fields). Their recipes replay with `scanpath-studio recipe --compare-words/--compare-sample/--compare-example` or `run_analysis_recipe(compared_datasets=…)`, and `combine_datasets` stacks datasets in Python.
- Scanpaths C and D in Compare now have B's trial controls: a slider and ◀ ▶ to page through their trials, a sort menu and their own trial filters, and their trial ids read as B's do.
- Scanpath B's row in Compare has a ✕: scanpath C takes B's place with its reading and settings, D takes C's, and with B alone Compare turns off.
- "Replay from this fixation" in a fixation's right-click menu opens the replay at that fixation.
- Right-click for a menu of what you can do there: on the Scanpath figure (a fixation, saccade line, word box or empty space), the replay, the preset tiles, a saved preset (whose ⋯ now holds the same actions, plus Export), the rail's layer rows, Undo and Redo (jump several steps), the ◀ ▶ trial steps (first, last, nearest starred or flagged trial), the dataset and trial pickers, the trial summary chips, the Compare rows (swap with A, open alone, use A's filters), the Corpus overview dots and the Data Management dataset table. A word box selects its fixations, copies its measures or opens its text in Corpus Analysis; the figure can be copied at screen or export size.
- A repository script, scripts/dundee_to_studio.py, turns your own copy of the Dundee eye-tracking corpus into a words table, a fixations table and a setup file, which the import screen's Start from → A setup file loads as a dataset with scanpaths drawn over the text.
- `figure_code(compare_extras=)` writes scanpaths C and D, with their dataset, tables, screen, name, style and fixation window, and `compare_source_options` can name a built-in or public dataset with `"source"`.
- A comparison drawn side by side or top and bottom has a right-click menu on each compared scanpath's panel: swap it with A, open it alone, give it A's trial filters or remove it; any panel copies the figure as an image.
- Corpus Analysis charts have a right-click menu: copy a point's value, the chart's data as CSV or the chart as an image, or open its export workspace; an Overview dot can be left out of the analysis, which unpicks it in the trial filters; a participant profile's trial table counts each trial's fixations flagged for review.
- Raw gaze can be drawn in one color: Raw gaze → Sample color → One color in the app, `--raw-gaze-color-mode one-color` or `raw_gaze_color_mode="One color"` in code. The replay follows it too; by time stays the default.
- Highlight words can mark the words a reader never fixated: choose Never fixated (`total_skip_flag`), offered whenever the Words table has a fixation count or total fixation duration. It also works in links, `render --highlight-column total_skip_flag` and Python, and Corpus Analysis shows it as Total skip rate.
- Share → Code can also write the code that opens the app on the view on screen, in Python (`app_link`) or as a `scanpath-studio open` command: choose **Open it in the app**.
- Share → Link has a **Show full link** button that wraps a long link so you can read all of it; **Show less** puts it back on one line.
- In Draw a scanpath, hold and drag to set a fixation’s duration as you place it or adjust an existing fixation without moving it.
- Draw a scanpath links the Fixations and Words tables to the canvas. You can draw several trials, add participant IDs, trial names and conditions, and save them together as one editable dataset.
- Share → Settings file shows the settings in the app, so you can read or copy them without downloading the file.
- Select several fixations or word boxes in the Scanpath figure one at a time: ⌘+click (Mac) or Ctrl+click (Windows, Linux) adds one to the data panel's selection, or takes it out again, and opens the panel if it is closed.
- Annotate single fixations and words with a flag and tags: right-click one in the figure, or pick several rows in the data panel and choose Annotate. A word's annotation can be applied to all readers of the text. Data Management → Annotations lists them in their own tables, exports each as CSV and imports them back; `read_annotations`, `write_annotations` and `scanpath-studio annotations export --table` do the same from a script, and the Export bundle's fixation and word tables gain `annotation_flagged` and `annotation_tags` columns. Annotation files from earlier versions still load; earlier versions read a new file without its fixation and word annotations.
- Numbers a table writes for "no value", such as -99, can be read as missing: the import names a code it finds, and *Missing-value codes*, `missing_codes=` and `--missing-code` set them.
- The import says how many rows are exact copies of earlier ones and can leave them out (*Remove repeated rows*, `drop_repeated_rows=True`, `--drop-repeated-rows`); the trial check no longer blames the Trial ID for them.
- Text files separated by spaces, without column names, or in another encoding can be imported: *File format* under each upload sets this with a preview, as do `delimiter=`, `header=`, `encoding=` and `--delimiter`, `--no-header`, `--encoding`; `.dat` files are accepted, and a file that is not UTF-8 is pointed out.
- Style the fixations and words you pick in the figure or the data panel: a Selected row in Filters & highlights and in Stimulus → Word highlights sets their mark and color, and a button by the table opens it. Exported and copied figures, share links, code and settings files keep the marks, unless you turn off Include the selection in Export or Share. From a script, use `selected_fixations=` and `selected_words=`, or `--selected-fixations` and `--selected-words`.
- The columns of popEye's fixation report (`uniform_id`, `trialid`, `itemid`, `fixid`, `start`, `dur`, `xs`, `ys`, `ianum`) are recognized on import.
- R data files (`.rda`, `.RData`, `.rds`) can be imported directly, in the app, Python and the command line: from a saved workspace each row reads its own table, and a list of tables with the same columns is read as one.
- The import warns when fixation start times and durations are not in the same unit, as in older Tobii Pro Lab exports whose `Recording timestamp` is in microseconds, and names the unit to choose.
- Flagged and tagged fixations and words can be highlighted in the figure, and fixations hidden, with your own shape, color and choice of tags: **Flagged** and **Tagged** in Filters & highlights, and **Flagged words** and **Tagged words** in Word highlights. The highlights are in exports, Compare and Replay; scripts read an annotations file with `add_annotations` or `render --annotations`.
- Corpus Analysis charts the texts themselves: Texts → Text characteristics compares their number of words and the mean of each word feature, such as word length or frequency, with a recipe that redraws the chart. `corpus --overview-spread none` and `plot_corpus_figure(overview_spread="none")` draw one value per group.
- The color scale menus mark the scales that don't suit amounts: Turbo and Spectral (rainbow) and RdBu (two-sided). Picking one shows the reason under the menu.
- Raw gaze samples colored by time have a color bar, in seconds since the first sample. Figures that draw raw gaze by time get it by default, which makes them a little wider; turn it off with Raw gaze → Color bar, `--no-raw-gaze-colorbar` or `show_raw_gaze_colorbar=False`.
- A replay with estimated start times can leave a pause between fixations (Playback settings → Fixation gap), and a note under it says how its timing was estimated. On every surface: `fixation_gap_ms` in a link, a settings file and Python, `--fixation-gap-ms` on the command line.
- Export → Export bundle has Code for this bundle: the Python or command-line code that exports the same trials, figures and tables. `bundle_code()` and `scanpath-studio export --print-code` write it without the app.
- `export_bundle` takes `scope=SomeTrials([...])` and `scanpath-studio export` takes `--trials PARTICIPANT:TRIAL ...` to export the trials you list.
- Raw gaze samples can be charted by word number: Axes > Axis layout has Word number over time, and `word_id` works as an axis field for samples in links, `render` and the Python API; each sample is on the word whose box it falls in, and samples outside every word box are counted under the figure and not drawn.
- The documentation has a Column names page: every field the import maps, whether it is required, and the column names it recognizes.

### Changed

- On position-over-time charts the fixation sequence line is now a staircase: flat for each fixation's duration, then a jump to the next fixation, as in the eye-tracking literature.
- The optional **Word order** picker lets you keep mixed IDs as labels and use the order of rows or a position column. **Automatic** uses the existing rules.
- PoTeC records how positions were reconstructed. The EyeGenBench importer keeps every model draw and links it to the original reader and trial.
- Trial ID now uses exactly the columns you select in all three tables. Include session or trial index in that mapping when it distinguishes recordings. Studio no longer appends repeat numbers.
- An eye column (`EYE_USED`, `EYE_TRACKED`, `eye`) now reads as `L` / `R` for every spelling of the left and right eye (`LEFT`, `Right`, …), in the app, the API and exports: a script that compares it with `"LEFT"` should compare with `"L"`.
- Gaze positions recorded as fractions of the screen (Gazepoint's FPOGX/FPOGY, Pupil Labs' normalized positions) are now scaled to the screen's pixels: the Recording setup screen in the app, screen_size= in Python, --screen-size on the command line, else 2560 × 1440, which the import says it assumed.
- Measure vs feature shows r and n inside the plot instead of in the chart title, where a long title cut them off, and draws its dots in the Figure style's primary color.
- The paper's corpus examples now use the same passages throughout and show word counts, mean word lengths and mean word frequencies for each passage.
- Clicking the Custom preset before changing any setting, or while it is already selected, now opens a dialog that shows where the plot settings are and offers to save a hand-edited figure as a preset, instead of only lighting the Custom tile over an unchanged figure.
- The data panel button now sits at the top-left corner of the figure, where the panel opens, and the trial summary menu sits at the right end of the trial row, right above the summary table, where it stays while the table is hidden.
- Notes that come and go with the trial or the settings (missing raw gaze or fixations, the fixation window, the settings Essentials hides) now appear under the figure, and the figure keeps its place, width and scale as you step through trials, switch presets (Illustration's arcs make it taller rather than narrower) or open the data panel.
- Corpus Analysis charts and the Comparisons convergence chart now draw their text in the app's font (Source Sans, or the system's sans-serif in a saved file where it is not installed) instead of the stimulus font, which was monospace by default; Chart layout → Font still sets another, and a saved recipe redraws in the font it recorded.
- When the positions that could not be read in a Fixations table are all `-`, the import now says these rows are usually saccades or blinks, and how to export and map the table so they are left out.
- The column mapping on Add dataset and Edit dataset is shorter: Event type, the landing position and the time units moved under each table's More fields (a field detection fills stays on the main grid), a time column names its unit only when it is not in milliseconds, the fields line up, the per-field value icon is gone (the ✨ hover shows the values), the ID counts read "24 trials found", the image folder and file name pattern are one Image files path, and Derive columns from text is now Extract IDs from file names or columns.
- The button beside the dataset picker that opens the data tables shows a single table, so it no longer looks like a copy button.
- The trial summary's right-click menu offers **Show only trials with …** for True/False fields too, and leaves it out for a field with the same value in every trial.
- Share links are much shorter: they name only the settings you changed, and which version of the defaults the rest are at, so they keep opening the same figure after an update changes a default. Links you already shared still work. An installed copy older than this release opens a new link with its own defaults.
- Draw a scanpath offers a practice sentence, shows the fixation count and total duration, and lets you right-click fixations, words and empty space without changing your selection. Resume a draft or edit a saved drawing directly from Scanpath View.
- Each public corpus' loader now lives in its own module. `load_potec` and `load_onestop` are imported from `scanpath_studio`, as the docs' examples do; importing them (or the rest of a corpus' loader) from `scanpath_studio.datasets` still works but warns that they moved.
- The Comparisons tab names readings by their participant alone (“SWIFT”, not “Participant SWIFT”), and the selected trial by its own name, marked “(selected)”, in the overlay's legend and the table. Participants with number ids are headed “Participant” once.
- Highlight markers with an open shape (circle, square, diamond, triangle) are drawn around the fixation instead of inside it, in every view and export.
- The install page says that an ARM Windows PC needs x64 Python or the Windows installer.
- The smoothed heatmap's colors start at zero, as its color bar says, so its lowest areas look slightly darker.
- Colors that looked alike with a color-vision deficiency are now different: scanpaths C and D in a comparison, the groups of Corpus Analysis, the High contrast palette's saccade types and the unclassified saccades. Share links from version 0.53 or earlier that compare three or four scanpaths open with the new C and D colors.
- The smoothed heatmap's color bar now shows milliseconds or fixations, and its color range can be fixed to compare trials. A saved range that a smoothed heatmap used to ignore now applies, and its Log scale lifts low values more than before.
- A replay no longer makes up times silently: when fixations have no recorded start time, the app shows the static figure and asks before it replays them at estimated times, and `render --animate` and `animate_scanpath` need `--estimate-onsets` / `estimate_onsets=True` (`estimate_onsets` in a link or settings file). Older links and scripts that replay such data have to allow it too.
- When only some fixations have a start time, a replay with estimated times keeps the recorded ones in place and estimates the missing ones between them, instead of laying the whole reading back to back.
- The All controls page also describes zooming the plot, the replay's play and step buttons, the Eye filter, each axis layout and the settings of scanpaths C and D, and names every setting as the app does.

### Removed

- Removed the Show positions before snapping switch that appeared above a figure with snapped fixations.

### Fixed

- Compare trials draws every reading's text under the scanpaths, so text or redaction blocks no longer cover fixations, in the overlay and in side-by-side and stacked panels. Exported figure layers are listed in the same bottom-to-top order.
- Exported PDF figures in Calibri or Carlito keep words such as "time" and "Position" searchable and copyable.
- Corpus group names drawn in their series colors above the plot now sit on the y title's row with room for every name, and move up a row instead of running into the title.
- Compare keeps each path’s fixations, word boxes and gaze samples separate even when a reader name matches a comparison label.
- Corpus Analysis bookmarks use stable measure IDs. Analysis recipes keep the selected word set when another reader has the same version and the original reader is filtered out.
- Corpus Analysis keeps groups with no matches empty in summaries and saved recipes. Clearing a filter still includes everyone.
- Corpus Analysis and the Texts table now treat each distinct set of word IDs and spellings as a separate version, even when just one word is missing.
- After a text edit, a uniquely identifiable target word follows its new position in a drawing. Ambiguous edits remain flagged for review.
- Check for updates no longer suggests a pip command when Studio cannot identify the installer.
- A missing fixation coordinate can be filled from its word box for display without moving the other coordinate. A partially recorded clock keeps the file order.
- Publication figures and separate export layers keep their meaning when legend labels change, Compare reports a fixation subset when a later path is shortened, and the data panel distinguishes fixations that share a displayed number.
- Corpus Analysis excludes shared stimulus values from participant averages. Reading summaries show how many observations contribute to each mean and leave totals blank when a required fixation duration is missing.
- Fixation exports preserve blank durations, and reading measures and similarity respect the same unassigned Word IDs.
- OneStop and MultiplEYE report omitted screens, and in an EyeLink EDF import a TRIALID that is blank or repeated adds its recording block number to the Trial ID (a repeated 3 in block 4 becomes 3_b4) while the original label stays in the trial metadata.
- When fixation and gaze coordinates have different headers, hover text identifies each source; Share keeps the mapping for gaze-only data and lists the recorded steps for derived fields; in the API, pass `column_names=data.column_names` after a merge drops table metadata to keep the original names in plots.
- An uploaded screenshot replaces the image for the selected reader, trial and screen in the preview and export bundle. Other screens keep their own images. A bundle reports how many screens lack a readable image when the image layer is on.
- Cancelling a desktop update from the About dialog stops the download cleanly and leaves the current version open.
- When sample data stands in for a missing corpus, it keeps its own metadata, filters and shared views. Opening Help preserves the current link. Saved designs and setup files keep the chosen settings without temporary controls, and Undo leaves trial-specific ranges with their reading.
- The recording setup labels estimated visual angles, and experimental analysis tables calculate visual angles only when the screen resolution, monitor width and viewing distance are known.
- Combining character boxes into a word no longer assigns fixations that fall in gaps between its rectangles.
- Fixations tables that hold more than fixations load their fixations only: map **Event type** (found on its own for Tobii Pro Lab, SMI BeGaze and GazePlotter exports) and saccade, blink and sample rows are left out, and a fixation exported as one row per gaze sample is read once. A Fixations column named exactly `timestamp` is now proposed as the start time.
- Gazepoint exports keep every fixation: the `USER` marker column is no longer read as the participant, which left out every row when it was empty, and gaze sample times under `TIME(…)` are read in seconds.
- OGAMA's fixation export loads, plain or in a ZIP: the `#` lines above its header are skipped, and its participant, start time, duration and fixation number columns are found. A delimiter at the end of every line (Tobii Pro Lab, Gazepoint and OGAMA exports) no longer adds an empty column to the column lists.
- Pupil Cloud fixation exports find their trial in `section id`, so they load without mapping it by hand.
- PDF exports keep the full figure, including the bottom and right edges of the plot frame.
- A Corpus Analysis recipe downloaded with no trial filters replays with `scanpath-studio recipe` instead of being refused as having no trial selection.
- In Comparisons, grid panels cropped by an axis range no longer leave a band of empty space below each row, and the overlay is sized to its figure.
- The Show controls button is no longer cut off at its left edge in browsers that draw scrollbars.
- A large text table that opens with `#` lines (OGAMA) is read as a stream instead of being held in memory whole.
- On a selection with no screen positions, the data panel button no longer covers the first words of the notice that takes the figure's place.
- A fixations table recorded by word, with no screen positions and no word boxes, no longer brings up the "Values in this dataset look wrong" notice; Data checks lists its missing positions as a note.
- Arc saccades no longer stretch a figure with a set axis range upward to fit arcs drawn outside that range.
- The Share link box no longer sits on a band of another shade in the dark theme.
- A Share link no longer picks up the recipient's own saved settings, such as a color range, an axis limit or a comparison, for what the sender left alone. Those settings stay saved for the recipient's next visit.
- With a large public dataset open, changing trial or any setting no longer copies the whole dataset: on OneStop a trial change takes about half the time. Started from the repository folder, the app no longer reads the files again on every click.
- `render --potec` with `-p` or `-t` also loads the readers and texts it compares with, so comparing two PoTeC readings works.
- The Data page lists the right number of screens, words and fixations for the four OneStop datasets before they are opened. The earlier figures also counted a report that repeats the question and answer screens.
- The Comparisons overlay follows Reverse horizontal axis and Reverse vertical axis on a chart, and draws screen Y top to bottom, as the main plot does. The grid follows Reverse horizontal axis and the horizontal limits you set.
- A link that opens a comparison no longer puts its own scanpath B, screens and comparison styles back after you change them.
- A shared link whose scanpath B comes from an added or public dataset now opens scanpaths C and D too.
- A settings menu closed right after opening it no longer opens again by itself on a slow connection or computer.
- Download draft on Draw a scanpath saves the drawing even when clicked right after an edit on the canvas, where the click could do nothing.
- Dragging on the drawing canvas in Safari no longer highlights the words as selected text.
- The Python code from Share → Code now loads scanpaths B, C and D from their own built-in or public dataset, so it runs without filling in file names.
- The data panel no longer keeps rows ticked after you switch to another screen or trial, and it keeps your selection, marked in the figure, when you switch tables or close it.
- Blink flags a fixations table already carries (`blink_before`, `blink_after`) are now kept on import, and "Near a blink" and excluding blink-adjacent fixations use them.
- A dataset with several screens per trial loads when some screens have fixations but no word boxes; the import names those screens instead of refusing the dataset.
- Marks on the picked fixations and words no longer disappear, and a quick second Cmd/Ctrl+click is no longer lost, while the data panel redraws.
- On an ARM Windows PC, the update check and the desktop updater find the Windows downloads instead of reporting that there is no desktop build.
- A dataset of your own named "Bundled demo" is no longer taken for the sample data when a settings file or an export names it, and its export no longer cites OneStop.
- `write_annotations` keeps the `favorite` of records given as a list, as it does for a table; only `star` was read before.
- The heatmap's color bar now shows the colors as they look in the figure, at the heatmap's opacity, so a word's color matches its value on the bar.
- Scanpaths C and D from the sample data open on the paragraph screen when scanpath B comes from another dataset.
- The code printed for a comparison under a palette no longer changes the saccade color and line of a scanpath C or D that sets only some of its style.
- With Auto on, the smoothed heatmap's Blur box shows the blur of the trial on screen; it showed one worked out from the whole dataset, without the raw gaze samples that widen it.
- Estimated fixation start times are used only to play a replay: the data panel's Onset column is blank where the data has none, a saccade next to such a fixation has a blank duration instead of 0 ms, and *NLD vs time* in Comparisons leaves out trials without a recorded start time for every fixation and says so.
- A table without fixation start times no longer takes another start time for them, such as the trial's (`TRIAL_START_TIME`), which made its replay show every fixation at once, or a saccade's (`NEXT_SAC_START_TIME`).
- `scanpath-studio render --print-code` writes the flags that say how your files are read (such as `--missing-code`, `--delimiter`, `--keep-columns`, `--setup-file` and `--screen-size`) into the code. It left them out.
- A chart by word number places fixations imported without a Word ID by the word box they fall in, instead of drawing an empty chart.

[Browse earlier releases on GitHub](https://github.com/lacclab/scanpath-studio/releases)
