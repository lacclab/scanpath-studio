# What's new

## In development

### Added

- Undo and Redo sit at the foot of the plot controls in Essentials too, Cmd/Ctrl+Z and Shift+Cmd/Ctrl+Z (or Ctrl+Y) undo and redo a plot change, and Help lists the keyboard shortcuts.

### Changed

- Using the Python API (`import scanpath_studio.api`, or the first `sps.…` call) no longer loads Streamlit, so a script or notebook starts faster.
- The README now leads with the released app and links to the Dev build from its pip install section.
- Open word profile and Open participant profile show a forward arrow instead of the external-link icon, and the wizard's empty ID fields read Not mapped like the fields beside them.
- A replay no longer starts playing by itself when the computer asks for reduced motion; press ▶ to play it.
- The import wizard and the Sample data description describe their tables without naming an eye-tracker brand.
- The Animation preset is now one choice among the presets, the only tile lit while the replay plays. Choosing it from Heatmap, Illustration or Gaze over time replays the Scanpath design, and choosing a static tile ends the replay. While a saved preset replays, choosing Animation again returns to it.
- The dataset wizard names what still blocks Add dataset in a line under the button.
- Switching to Heatmap, a palette or the next trial keeps the old figure on screen, dimmed, until the new one draws, the trial's info row dims while the next trial loads, and Use this heatmap range for other trials sits under the figure so the figure no longer jumps down.
- ✏️ Edit dataset shows the dataset's saved column mapping plainly instead of as amber suggestions to check; only a table added in the editor is marked as guessed.
- Draw a scanpath asks for a passage on its empty canvas and shows the clicking hint once there are words; its Zoom and Prepare figure's File format are rows of buttons instead of browser selects, and Draw's Back button is now ✕ Close (✕ Cancel when it discards edits to a saved drawing).
- Corpus Analysis Groups matches Texts and Participants: its Reading measure picker sits beside Figure style under the same name, Group means shows their dot-and-range chart with one row per group (its CSV gains min and max columns), and differences use a true minus sign; Side-by-side summary bars picks its measures in Chart settings.
- Find a setting now matches what you type as one piece of text, so "font" no longer lists unrelated settings; the Export tab's Current figure heading is a section heading rather than a page title; and Share's Copy link button looks like the app's other buttons.
- The Gaze over time axis reads "Seconds since the trial's first fixation onset", which is what it counts on every screen of a trial.
- Trial filters show “All values” when no category is excluded.
- Current figure and Prepare figure now offer the same five formats. You can download a TIFF directly or save an edited figure as an offline HTML page.
- GIF and MP4 exports show the frame count and elapsed time once, above the progress bar.

### Fixed

- Corpus Analysis → Groups with Compare two groups off no longer regroups the group's words and fixations on every widget change, so its views respond faster on a large corpus.
- A fixation report that maps no Text ID beside a Words table that does now takes each reading's text from the Words table (saved datasets too, when they open), so Comparisons' Same text, Export by text (`export --text`, the API's `OneText`) and Scanpath Compare's same-text marker see the same texts as Narrow by text and Corpus Analysis.
- Compare's Trial B, C and D pickers name the participant on every reading of a trial ID several readers share, the first one included, instead of leaving one of them as the bare trial ID.
- Compare's summary table above the plot has a row for scanpaths C and D, in their colours, as it has for A and B.
- The data panel's Word column names the word box a fixation falls in when the data gives the fixation no Word ID, as the reading measures do, instead of leaving it blank.
- A screen with no fixations, in a trial whose data has screens, now says "This screen has no fixations" in the note above the plot, on the greyed plot controls, in Scanpath B's note and in the replay error from the API and `render --screen`, instead of naming the whole trial.
- The selected option of a segmented control (such as Essentials | Full) now has enough contrast to meet WCAG AA.
- The dataset and Screen pickers show their whole value, such as Sample data or 3/6 · Paragraph, instead of cutting it off.
- A link or Open button whose trial the dataset doesn't have now says so, instead of blaming the trial filters; when the filters do hide it, a Clear filters and open button opens it.
- In narrow windows, the dataset and trial pickers stay readable when filters leave a single trial with multiple screens, including in Compare.
- In a window about 700 to 1000 px wide, the dataset and trial pickers keep their width when the trial row wraps, the dataset picker taking a line of its own if it must, instead of shrinking to a sliver.
- In the dark theme, primary buttons and blue text on the page (links, the Data page's table names, a selected tab) are now readable at WCAG AA contrast, and keyboard focus in the header shows a ring instead of looking like the current page.
- A settings file that can't be applied now says why under the Restore settings box, and keeps saying it until the file is removed, instead of only in a brief notice at the top of the page.
- Bulk exports show progress and the result once and hide the previous download during a rebuild. Dataset loading and desktop updates show a single spinner beside the active step.
- Scanpath B uses its own dataset’s filter fields and reports readings excluded because the tables disagree. Numeric filters and chips now check every reading in the current dataset.
- Saved fixation windows use the same one-based indices for every reading in a comparison, including whole numbers written with a decimal point.
- The open command checks for Streamlit’s ready response before using an existing server. A truncated response no longer interrupts startup in the CLI or desktop app.
- The trial picker and export bundle count each reading once even when its text ID is missing on some rows or varies within the reading.
- Highlight borders, text and underlines now interpret true and false strings in custom word columns consistently with the stimulus panel.
- Scanpath View warns about mismatched overlays in the app and saved figures, distinguishes screen and trial time, and keeps controls within reach on narrow screens. Imports flag missing positions, and Corpus Analysis clarifies which screens and readers contribute to each summary.
- Export shows one trial count after screen selection and one Cite menu. The dataset editor distinguishes screens from trials. Trial selection, comparison tables, column mapping, annotations and word profiles repeat fewer labels.

## Release v0.51.0

### Added

- Compare draws up to four scanpaths: in the app, Add scanpath C and D under B's row pick each one's dataset, trial and screen, kept by a Share link and a settings file; `compare_scanpaths` and `animate_scanpath` take scanpaths C and D through `extra_scanpaths` (each from A's dataset or its own, as a `CompareScanpath`), and `render` takes them with `--compare-extra PARTICIPANT:TRIAL` (named with `--compare-extra-label`), overlaid, side by side, stacked or replayed on one clock.
- `figure_options(choices=True)` also gives each option's kind of value, its bounds, the `render` flags that set it and a description of what it does.
- Scripts can read and write the favorites, tags and notes on the built-in and public datasets, such as the sample data, with read_annotations, write_annotations and the annotations command, as on a dataset you added.
- `save_figure` and the CLI's `render --animate` write a replay as GIF or MP4, with the app's Resolution (`scale` / `--scale`) and Frame cap (`frame_cap` / `--frame-cap`).
- Export bundles can be written from Python with `export_bundle` and from the command line with `scanpath-studio export`, giving the same ZIP the app builds from the same choices.
- A data panel beside the Scanpath plot lists the trial's fixations or word boxes; clicking a row rings it in the figure, and clicking a fixation or word box in the figure selects and scrolls to its row (link: data_panel=Fixations or data_panel=AOIs).
- Render a figure saved by Share → Settings file or an export bundle with the render command’s --settings option or the Python function figure_from_settings.
- Replay timestamped raw gaze alone or alongside fixations. Choose the current point, a timed trail or full history, step through individual samples, and carry the display into shared replays and movie exports.
- A reproducible benchmark compares CSV import results, diagnostics, time and peak memory with PyArrow.
- Fixations placed by Word ID without x/y can now be drawn where they landed in the word: map a Landing letter (1 = the word's first letter) or a Landing offset in pixels, and each fixation sits over that letter or offset instead of the box center.
- A time column's unit can now be declared on the mapping (seconds, milliseconds, microseconds or nanoseconds), so a duration or timestamp column whose header doesn't name its unit is read correctly; it is the unit box under the column on the import screen, and duration_unit / timestamp_unit in a mapping for the API and render.
- A fixation table without a Duration column, such as a model's predicted scanpath, now loads: its fixations draw at one size, the heatmap counts them, the replay gives each 250 ms, and duration measures are left empty instead of 0 ms.
- Saccades can be drawn as the tracker recorded them: when the fixations carry recorded saccades (Data Viewer's NEXT_SAC_START_X / NEXT_SAC_END_X columns), Saccades → Source → Recorded draws each from its own start to its end point (link saccade_source=Recorded, --saccade-source recorded, saccade_source="Recorded"); Derived, between consecutive fixations, stays the default. The saccade table lists the recorded saccade beside the derived one.
- Open and edit a right-to-left Hebrew scanpath alongside the English example in the dataset picker.
- A blank count in the dataset table ("Not counted", "Not applicable", …) now says why on hover.
- The Debug panel's log download now records the app's version and commit, how it was installed, the Python, platform and main library versions, and the size of each added dataset's words, fixations and raw-gaze tables, so a bug report says what ran.
- The experimental Data checks (with `SCANPATH_EXPERIMENTAL=1`) and `check_data_health` now also report fixations that overlap in time (one ending more than 1 ms after the next begins, or two sharing an onset, compared per eye) and fixations more than a tenth of the screen past its edge. The Scanpath view's notice about wrong-looking values does not include them.
- Each GitHub release now carries SHA-256 sums and a build manifest for the wheel, the sdist and the desktop downloads, with signed build provenance for each, which `gh attestation verify` checks.
- The CLI guide lists the environment variables an installed or self-hosted copy reads.
- Compare's scanpaths C and D now have their own fixation and saccade styles, label pattern, fixation filters and index window, carried by the link, the settings file, the CLI and the copied code.
- Box and lasso select in the Scanpath figure's toolbar pick every fixation or word box inside the shape in the data panel, opening it if it is closed. Other figures no longer show these two tools, which did nothing there.
- A built-in Example study of generated readings by six fictional readers (two groups, two conditions, three English texts and one Hebrew one, with 500 Hz raw gaze), opened from the dataset list, a link with `?source=example`, `--example` in the CLI or `load_example_data()` in Python.
- Scanpaths C and D from another dataset than A's: Share → Code now loads them from their own tables, as it loads B's, instead of leaving them out; `render` takes their tables with `--compare-words-c` / `--compare-fixations-c` (and `-d`) and `figure_from_settings` with `words_c` / `fixations_c`, also for a settings file that holds one, which now records their screen size.

### Changed

- A multipart dataset whose Words table has screens with no fixations (screens the recording missed) now loads, with a warning naming them, instead of being refused; those screens show their word boxes with no fixations.
- Compare's scanpath B lists every reading any of its tables has, as A does: a reading with words or raw gaze but no fixations is offered and drawn without a scanpath, B's raw gaze follows B's filters, `compare_scanpaths` and `render --compare-raw-gaze` accept such a B, and a replay whose B has nothing to replay shows A alone with a warning instead of raising. In `compare_scanpaths`, a table of B's dataset left out (`fixations_b` beside `words_b`) is now empty rather than A's, and `raw_gaze_b` alone makes B a samples-only dataset of its own rather than a reading of A's.
- The API and the render command now refuse an opacity outside 0–1 for every layer (word boxes, heatmap, raw gaze, stimulus image), not only for fixations and saccades.
- An export bundle's words table from a OneStop dataset gains a stimulus_font_weight column (700 on the Title screen, 400 elsewhere).
- Data checks are now experimental: the Data Management panel, `scanpath-studio check` and `check_data_health` need `SCANPATH_EXPERIMENTAL=1`. The Scanpath view still warns when most of a table looks wrong.
- render --order-label-position also takes top, center, middle and bottom, as the API does.
- scanpath-studio analyze and api.analysis_tables run about a quarter faster, and the app's Participant summary no longer recomputes every trial's summary, with the same output.
- Replays build about four times faster through animate_scanpath, render --animate and GIF/MP4 export, with the same output.
- The Scanpath view reruns a little faster: a trial's screens are listed once, not on every rerun.
- `save_figure` and `render` refuse a size option that doesn't fit the output file in the same words, each naming the option as it spells it; `scale=2` given with a publication or panel-proof output, which passed as the default before, is now refused like any other scale, and so is a scale given beside a PNG's print width, which it used to ignore.
- `api.CANONICAL_FIGURE_DEFAULTS` now holds every figure option, the replay's included, so passing it whole to `compare_scanpaths` raises `TypeError`; pass `figure_options("comparison")` (or `"static"`, `"animation"`) for the builder you call.
- A `render` or `open` flag that sets a figure option to one number or one choice now takes the choice in any spelling or alias (`--heatmap-style word_boxes`, `--saccade-style dashed`, `--compare-layout side_by_side`) and a whole number written as `12.0` (`--title-size 12.0`), refuses `nan` or `inf` (`--heatmap-sigma nan`), and quotes a refused value as it was typed; `--stimulus-image-origin` refuses `nan` or `inf` too, and a static render (no `--animate`) given an out-of-range `--grow-start` or `--fade-opacity` used to ignore it and now fails. `api.compare_scanpaths(layout=…)` takes the same spellings as `--compare-layout`.
- A saved file whose format version is not a plain whole number (null, true, 2.5, "abc", " 10", "+10") is refused as not that kind of file rather than read as a guessed format, and a settings, designs or saved-work file nested too deeply to read is refused instead of stopping the app; a version written as "2" or 2.0 reads as 2 in every saved file.
- A draft file, analysis recipe, cohort snapshot, saved work or EyeLink study folder from a newer version of Scanpath Studio now says it comes from a newer version, names both format versions and says to update, in place of the message each one gave before.
- Corpus Analysis → Per participant's views no longer go through every participant's rows on every click: Fixation duration over time, Saccade vs fixation duration, Per-trial trend, and, with `SCANPATH_EXPERIMENTAL=1`, Reading summary, Progressive vs regressive and Landing-position curve (Reading summary saves about 0.7 s a click on the sample data).
- Importing an annotations file in a newer format now shows a notice in the app or a warning in a script and reads the fields this version recognizes.
- The Python API and render command reject figure options outside their documented ranges. Share links report and skip those values while applying the other settings.
- Share links and links from Python and the CLI now use the figure option names for fixation windows, replay styling and axes. Existing links still open.
- Figure settings files now store the figure options together and name the saved view mode. Older settings files still restore.
- Share links use the Python option names for comparison layouts, legends and drift correction. Existing links still open with their original settings.
- The render command and Share → Code use Python figure option names for CLI flags. Both positions of a switch can override saved settings, and existing commands still work.
- The Hover fields menu loads its field lists when opened and keeps the selected order through Undo and dataset changes.
- Title, caption, legend, and coordinate grid controls load when their menus open and show settings restored by Undo, saved designs, or files.
- Layer colors, line styles and fixation filters follow the current plot settings when you reopen their controls after Undo or loading a saved design.
- Share links, saved figures and local recovery now share their figure-field definitions.
- The Scanpath view builds each layer’s settings when its menu opens, reducing the work done while browsing readings.
- Layer switches, axis choices, playback settings and comparison layouts now follow changes from Undo, saved designs and settings files even while their menus are closed.
- Applying a design, palette, or settings file updates the figure directly, including settings in closed menus.
- The export panel remembers print settings, bundle contents, and replay options when you switch views.
- Corpus Analysis keeps its chart and reading selections when you switch panels. Either page selector now changes the same page of comparison results.
- Dataset editing keeps draft text and column mappings when their controls close.
- Designs exported from My presets store 18 plot settings under their option names; designs and recovery caches saved earlier still restore them, but an older version skips those settings in a design exported now or in a session saved now.
- A file passed to the API as a `pathlib.Path` now gets the same reader label as the same file passed as a string, so files from several folders keep their folders (`r1/fixations`) instead of reading `fixations#1`; scripts that passed `Path`s from several folders get new reader IDs.
- Opening a large dataset you added is faster: the Share link checks the dataset's contents only once you open Share.
- The raw gaze samples no longer get a legend entry unless you turn on Raw gaze → Legend (`--show-raw-gaze-legend`, `show_raw_gaze_legend=True`); once on, the entry stays in the replay through blinks and tracking loss.
- The experimental similarity table under Comparisons (with `SCANPATH_EXPERIMENTAL=1`) is no longer scored again on every click, and it and the Convergence curves are kept through a filter change that leaves the readings they compare as they are; a card shows while slow scoring runs.
- On Edit dataset, the screen size is estimated from the data only when Re-estimate is clicked, so the button is always offered for a screen saved as an estimate and no longer shows the size it would give; an estimate that matches the current screen says so.
- Editing a dataset's column mapping now works from a copy of the files it was added from, which the app keeps with the dataset whether it was added in the app, with `add_dataset` or with `scanpath-studio add`, so every column in them can be chosen, including those not kept when it was added, and Merge character boxes into word boxes can be turned on or off; datasets added with an earlier version keep the old behaviour until added again, and running an earlier version on the same saved data removes every dataset's copy.
- The original hand-drawn example is now listed as "Hand-drawn sample (English)", so figure titles and export file names built from the dataset name use the new label.
- A dataset you added opens faster after a restart, because the app no longer reads through all its rows to recognize it. 📂 Available datasets also keeps its counts across the first restart after you add or edit it, unless it was counted while open with fixation preprocessing on or with stimulus images attached.
- Figure settings built in a script (`FigureSettings(...)`, `FigureSettings.from_mapping`, `with_overrides`, and the `plots` figure builders' `settings=` and keyword options) now refuse a value out of range or none of a field's choices when they are built, as the `api` calls already did, even for a setting that figure would not draw. `None` is not read as a choice field's default.
- Scanpath Studio now needs Streamlit 1.68 or later; the header wordmark is back to its intended size, and the spacing around dividers in the data editor stays even under Streamlit's new divider layout.
- The first-visit welcome beside the sample reading is now a light notice whose buttons are no longer cut off under the header, and its Replay this reading button is now Take a quick tour, which names the guided tour it starts.
- The sample reading's guide, renamed from Replay a sample reading to Take a quick tour, now has six steps: a welcome, the replay, picking a trial, the presets, Export and Share, and Essentials or Full.
- Essentials' More lists name each Full feature on one short row, with its description on hover; picking a row or Switch to Full opens Full mode.
- The hosted apps install with uv from requirements.txt instead of conda, so they start faster after a restart. The repository's environment.yml is gone: conda users create an environment with Python and pip and run `pip install -e .`.
- Compare readings is now called Compare trials, in the app and the docs.
- The dataset that ships with the app is now called Sample data in the app, the CLI help, the API docs and new saved files, so `{dataset_name}` in titles, captions and export file names now expands to "Sample data", and the dataset library's Kind column says Sample instead of Demo; settings files, annotation files and scripts that name it "Bundled demo" still open it, and a dataset of yours already named "Sample data" keeps its name, is listed as "Sample data (yours)", and is the one a file or script naming "Sample data" means on that computer.
- Public datasets are listed like any other dataset: Select dataset and Compare's Dataset B offer one once its files are on this computer (a link still opens one that isn't), + Add dataset → Open a public dataset shows them in the Dataset library, OneStop is one row there that asks for the reading regime, a dataset not fetched yet reads Not downloaded (Opens in the desktop app on the online demo), and the new Public datasets docs page lists them all.
- The name Example study now belongs to the built-in example study. A dataset of yours saved under it keeps the name and is listed as Example study (yours) beside the built-in, and scanpath-studio render --settings still reads a settings file that names it as yours, but no dataset can be added under the name any more: the add screen names it Example study (uploaded), and scanpath-studio add and add_dataset refuse it, --replace included.
- A reader_group, condition, text_title or text_language column in your own tables is now kept by default, as your file holds it, when you add a dataset or load one in Python, and the trial filters, chips and Corpus Analysis groups offer it; before, it was dropped unless you chose to keep it.
- The bundled demo's sample data no longer ships inside the pip package (8.4 MB down to 1.9 MB) or the desktop app: the app, `render --sample` and `load_sample_data()` download it (about 7 MB) the first time it is used, so that first use needs an internet connection, and the new `download_sample_data()` fetches it ahead of time.
- Select dataset lists Example study first and Sample data second, Sample data only once it is downloaded and the two hand-drawn samples only while one is open; they stay in the Dataset library, links and saved sessions that name one still open it, and a fresh session without the sample data opens Example study.
- Open a public dataset, in the + menu and in Data Management's Add dataset menu, is marked Beta and says how many corpora there are so far.
- The desktop app and `scanpath-studio` now open with no dataset: the Scanpath View page with no scanpath, its dataset picker reading No dataset open and Open your recordings where the figure stands, with Import files and Draw a scanpath, a line naming your own datasets once you have some, and a line to try Example study, Sample data or the Dataset library; they reopen the dataset you last had open, links still open what they name, the online app still opens the sample data, and leaving an import, a drawing or a load with nothing to go back to returns there instead of to an example.
- Buttons that read as plain text now look clickable: Figure style in Corpus Analysis is a bordered pill, Add scanpath, Back to texts, Clear filters, Edit in Full, Switch to Full, Undo, Re-estimate, Go to Data Management and Dismiss on the backup reminder, the Annotations pointer and the About dialog's Troubleshooting and Debug are bordered buttons, and dataset names in the Dataset library are drawn as links.
- Any Example study reading opens as a drawing to edit: **Draw this reading** in Data Management, or **Start from an Example study reading** in the drawing editor, and `example_reading_draft` in Python. The two hand-drawn samples leave the Dataset library; old links to them still open.
- Settings files now list scanpaths B, C and D together under `selection.compared` (schema 12). Files saved by earlier versions still open; a file saved now opens in an earlier version without its comparison.
- Every on/off switch (the `SCANPATH_*` environment variables, a link's on/off params such as `?debug=`, and `hollow` in `--style-a` / `--style-b`) now reads `1`/`true`/`yes`/`on` as on and `0`/`false`/`no`/`off` as off, in any case; `SCANPATH_PUBLIC_DATASETS=off` now hides the public datasets.
- Without a mapped Text ID, trial IDs are no longer treated as texts: Comparisons no longer offers Same text or Same participant (other texts) and a link asking for them opens on the default field, Export's All trials of one text, `export --text` and the API's `OneText` say a Text ID must be mapped, and the Narrow by text filter, Scanpath Compare's same-text marker and Corpus Analysis' groups no longer use trial IDs as texts.

### Removed

- `render --compare-with PARTICIPANT:TRIAL` is removed: name scanpath B with `--compare-participant ID --compare-trial ID`. The hidden `--colorbars` and `--colorbar-*` spellings are removed from `render` and `open` too; use each bar's own `--fixation-colorbar-*` / `--heatmap-colorbar-*` flags. Each removed flag now says what replaces it.
- The metadata field registry that the participant, trial and text metadata loaders return no longer carries `n_unique`, which nothing read; count a column's distinct values from the table, `meta.frame[column].nunique()`.
- Settings files and the exported plot_config.json no longer carry raw_gaze.synthesized, which was always false. Files that have it still load.
- Composite trial and participant IDs in the pre-v0.33 spelling (a `_` inside a part left unescaped) are no longer found, and the `plots` replay and comparison builders called without `settings` use the standard figure defaults.
- Link parameters from before v0.48 are ignored: `show_colorbars` and `colorbar_*`, `show_title_caption`, `hide_fixation_numbers`, `trial=` (use `trial_id=`), and `source=onestop_public` with its `onestop_*` options; a legend position without a side such as `above` or `top-left` is refused by links, `render --legend` and the API's legend options; and old setup files lose their `col_map_*_paragraph` keys and pre-v0.30 derivation and kept-field shapes.
- A settings or setup file that states a schema from before v0.48, and a preset file from before v0.33, is refused with a message saying it comes from an older version; older preset files and recovery caches open without their shared colour-bar, combined title-and-caption and "Snap above words" settings, a cache from before v0.33 drops its annotations, a recipe without its trial selection asks to be downloaded again, a link, preset or cache without a duration scale opens on the current default, and a dataset that v0.31's Save changes left without word boxes is no longer repaired when it opens.

### Fixed

- Corpus Analysis's per-word views no longer average readers who saw different words under one word id (answers in an order drawn per reader, feedback on the reader's own answer): Per text and the Groups word views pool one word version at a time, the most-read one unless you pick another under **Word version**, and analysis recipes record and replay that version. A recipe saved before this from such a screen replays the most-read version.
- The sentence, trial and participant summaries are now built the same way on the Data page, in the Export bundle's analysis tables, by `scanpath-studio analyze` and by the API's `analysis_tables`, `trial_summary` and `reader_summary`. Each now carries skip and regression-in rates for words that brought no reading measures, and the Data page's summaries gain saccade sizes, regression rate and question accuracy.
- OneStop's Title screens, which the experiment drew in bold, now label their words in bold, and a Words table can declare each word's weight with a stimulus_font_weight column.
- The dataset library and the current dataset's Overview show Unknown under Participants for a dataset with no participant column, instead of counting its placeholder reader as 1.
- The Scanpath view no longer shakes back and forth at some window sizes in browsers whose scrollbars take room (Windows, Linux, a Mac set to always show scroll bars): the page keeps its scrollbar's room, so the figure's fit no longer flips as the scrollbar comes and goes.
- Turning Debug mode on or off adds or removes the Synthetic test trial in the dataset list right away, with the Debug drawer kept open, instead of on your next click.
- Deleting a downloaded dataset under Saved work closes the confirmation and confirms what was freed at once, instead of leaving the dialog open to say the dataset is no longer on this computer.
- The docs name the controls as the app labels them now: My presets and the Presets tiles, Playback settings → Speed, Share → Settings file, Illustration label → Label text, Show title and Show caption, and Compare + Animate.
- A Trial ID check still due after ✅ Add dataset or ✅ Save changes no longer crashes the app when ♻️ Reset or 💾 is clicked, and no longer reports on another dataset opened in the meantime.
- `illustration=True` in the API and `render --illustration` now hide raw gaze over fixations and keep it on a dataset with only raw gaze, as the app's Illustration view does.
- On a shared server, such as the hosted demo, one person turning a layer off no longer greys that layer's settings in another person's Scanpath rail.
- The panel proof's settings-file help names the Share tab's Settings file view by its current label.
- A legend or key stacked at an inside spot no longer runs off the figure's edge after an earlier one at that spot made room for a legend elsewhere.
- While a layer is off, every greyed row in its settings menu now says so in its tooltip, including rows such as the heatmap's color Range, the stimulus image's File, Opacity, Offset and Scale, and the per-scanpath rows in Compare.
- The Landing distance field's tooltip on the column mapping no longer says it is detected from an EyeLink column: EyeLink's interest-area report has no such measure.
- Merging character boxes into words keeps main-text characters whose Block or Screen ID is blank.
- With a numeric Color by, a comparison's colour bar comes from whichever scanpath draws filled fixations: it is drawn when scanpath A has none (no fixations, all hidden, or hollow markers), no room is kept for a bar that is not drawn, and its colour scale no longer stretches over fixations the Hide options drop.
- A comparison built directly with the plotting module (make_comparison_figure) accepts its layout in any spelling ("Side by side", " STACKED ") and refuses an unknown one with a ValueError, instead of drawing an overlay on screen axes and side by side on chart axes.
- Comparisons → View → Overlay draws each reading's name as written, so a name with \<, > or %{ no longer turns into formatting or breaks the hover.
- Comparisons → View → Overlay: the colour bar follows the colour-bar switch and style controls, appears when the first reading has no fixations, and takes room beside or below the plot instead of shrinking it; relative marker sizes span every fixation drawn, including those the Hide options would drop elsewhere.
- The setup guide's Done button on its last step now hides the card at once, as Close guide does, even while a busy upload is still being handled.
- When comparing two datasets, scanpath B’s trial filters keep their selections as you use the app.
- Share’s Python and CLI code now use the replay format, resolution and frame limit selected in Export.
- Static scanpaths and comparisons both apply their fixation filters when drawing a figure.
- A built-in dataset opened with a changed mapping now marks the columns the app rewrote to match its words and fixations (a padded or shifted Word ID, positions filled from word boxes) as converted in their source labels and exports, as an uploaded dataset already did.
- After ✏️ Edit dataset maps a raw gaze table's Text ID, its unique text ID column names the column it was read from, as adding the files with that mapping already did.
- Compare now restores word boxes and text when an older saved dataset still has its words assigned to a placeholder participant.
- Python replay code now includes the selected fixation window. Code for replaying two readings also preserves their labels and the selected stimulus.
- Scanpaths built from tables with repeated row labels now show the correct fixation hover and text line for each reading.
- Fixation windows in scripts and links require positive whole indices for both readings.
- Restarting the app preserves the fixation marker scale of an imported design that uses the default scale.
- When a fixation window leaves the second reading empty, replay shows the first reading’s styling controls and keeps the second window available to adjust.
- Following a table link in Data Management keeps that table in view even while the page is still laying out the previous selection.
- Settings in an export bundle now preserve the word-hover measure, explicit empty hover lists and stimulus image opacity when the figure is reopened. An explicit empty saccade-type filter now hides the lines and arrows for that reading in the app and in comparisons.
- Sliders and their number boxes stay in sync after Undo and trial changes. If a drag and a typed value arrive together, the typed value wins.
- Replaying two readings from a saved settings file keeps the legend labels shown in the app.
- A saved figure uses its selected screen’s canvas when rendered in Python or the CLI, including when the dataset editor uses a different screen size.
- Opening a saved comparison with a fixation range on reading A keeps reading B complete when its range was left at the full reading.
- Changing the primary reading keeps the comparison on the selected participant, including when several readers share a trial ID. Restoring a recording setup uses the dimensions from the file even after earlier manual entries.
- Co-replays of two gaze-sample recordings now play when a fixation color field is selected and neither reading contains fixations.
- Share reopens on the last selected section. The Per sentence summary remembers its measure and aggregation when you return to it.
- Trial sorting, corpus analysis choices, panel proof settings and Share code preferences survive closing their panels. Saved import setups reopen all filename derivation lines, and reselecting a metadata ID keeps the chosen columns.
- Saving a hand-drawn scanpath keeps text, reading direction and fixation edits submitted with Save.
- ✅ Add dataset and ✅ Save changes keep a field changed just before the click, instead of saving its previous value.
- The headless API recomputes a result when a table you passed in was edited in place, instead of returning the result for its earlier values.
- The dataset table no longer recounts your added datasets each time the app restarts, and a corpus that isn't on disk no longer shows counts taken from the sample data shown in its place.
- Fixations whose X or Y column holds whole numbers (or float32 values) now load when the other axis has blanks, instead of failing with "Invalid value … for dtype 'int64'"; those fixations are placed at their word's box center, and both columns now say so.
- The experimental Convergence curves under Comparisons (with `SCANPATH_EXPERIMENTAL=1`) now update when the selected reading's fixations change while their totals stay the same (two fixations trading places, say), instead of showing the curves of the reading before.
- A Raw gaze table that Add dataset leaves out because its mapping is incomplete no longer leaves that mapping on the dataset.
- A Raw gaze table uploaded on the Add dataset screen keeps IDs such as `001` as written, so its samples find the readings they belong to.
- A table read from several files, or from a zip of several, no longer turns its number and true/false columns into text when one of the files holds only its header.
- An export bundle with metadata tables but no data table, built after the Table format choice was cleared, writes them as CSV files instead of files ending in .None.
- Corpus Analysis's participant, trial and sentence summary tables and the participant's reading summary now match the Data page's, including the computed skip and regression rates on words that brought none.
- A colour range saved in a design or kept across a restart keeps its fractional ends instead of being rounded down to whole numbers.
- Figure text in an imported presets file (title, caption, Illustration label and legend labels) loses its markup, as a link's and a settings file's does, so a shared file cannot put a working link into your figure.
- Importing an annotations file whose JSON is nested too deeply to read now says it is not an annotations file, instead of stopping the app with an error.
- The EyeLink import reports a session whose ASC file has a cut-short EFIX, START or END line by quoting that line, instead of an unexplained "list index out of range".
- `render --settings` and `figure_from_settings` now say a settings file is nested too deeply to read, instead of failing with a recursion error.
- A settings file, saved design or recovered session holding a whole number too large for the app (hundreds of digits) now skips that one setting instead of stopping with an error.
- A settings file whose short- or long-fixation flag threshold or a legend's size is infinite now restores its other settings instead of stopping part-way with an error.
- A settings file holding a list where the fixation marker shape, the marker size scale or a fixation flag's marker belongs now restores its other settings instead of stopping part-way with an error.
- `figure_from_settings` and `render --settings` now say which setting must be a number when a settings file holds something else for the stimulus image scale, its offsets or the replay speed.
- A Mermaid CDN outage no longer fails the docs build once the site has been built before.
- A side-by-side legend too wide for its edge, the size key above the plot and the highlight note no longer overlap the plot or each other.
- A dataset stored and then removed again from a script (`scanpath-studio` or `api.remove_stored_dataset`) no longer makes app tabs opened before it reload before they can save.
- Opening the app in two tabs at once no longer makes the second one skip your saved session with "Your last session didn't finish opening".
- A table without a trial or text ID column no longer takes its stimulus_font_px or stimulus_font_family column as that ID.
- Corpus Analysis's Per text skip and regression rates are computed from the fixations when the dataset brings no flags of its own, as its summaries are (with SCANPATH_EXPERIMENTAL=1).
- Corpus Analysis shows a loading card while it summarizes a new selection's readings, and keeps far less of each selection in memory.
- Controls above the plot and in the plot-controls rail line up: + beside the dataset picker, the sort, filter, data-panel and edit buttons beside the ◀ ▶ arrows, the Screen picker beside the trial picker (its label no longer wraps), the Compare readings and Playback switches, and the palette tiles, whose Colorblind-safe label is no longer cut off.
- Icons in icon-only buttons, such as Open the data tables and Save the plot settings as a preset, sit in the middle of the button.
- A PDF export whose trailer lacks its /Size or /Root entry is now saved without the citation stamp, instead of failing.
- Scanpath figures no longer jitter between two sizes in browsers that always show scrollbars.
- The Scanpath A and B titles in the layer menus sit on their own line, so they are no longer cut off.
- In Full mode, the Layers, Axes and Figure menus open with every setting already in place, instead of filling in a moment after they open.
- A Words table whose word boxes are x and width no longer has its right_to_left column proposed as the boxes' left and right edges.
- Sample data that isn't downloaded yet now opens in the normal Scanpath View, with the dataset picker and its download where the figure goes, and the first dataset opened after an empty start gets the same hover fields and defaults as a fresh session.
- A highlighted span's outline now follows the same visual lines as Color by line, so a taller word on a highlighted line no longer gets an outline of its own.
- Second-pass time, run counts and rereading flags are now right for fixations whose Word IDs load as a nullable integer column, where a fixation outside every word used to merge two visits.
- `render --settings` and `figure_from_settings` now draw a saved comparison's scanpaths C and D, each with its own fixation window, style and legend name, as the app does. A C or D from another dataset is left out with a warning unless its tables are given.
- A settings, designs, annotations or recovery-cache file nested more than 256 levels deep is refused the same way on every Python. Python 3.14 reads far deeper nesting than earlier versions, so such a file was opened there instead of being reported as unreadable.

[Browse earlier releases on GitHub](https://github.com/lacclab/scanpath-studio/releases)
