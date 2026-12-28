# What's new

## In development

### Added

- Texts, Participants and Text characteristics in Corpus Analysis can show every text or participant side by side, from the lowest value to the highest, with **Show** (`corpus --kind ranked`, `plot_corpus_figure(kind="ranked")`).
- Measure vs feature can plot the words of all texts together, draw the mean along the feature instead of a straight trend, and spread overlapping dots sideways (`--feature-line`, `--feature-jitter`).
- Group means & difference can draw bars with SEM or SD error bars, has a Chart layout panel, and its CSV gained `sd` and `sem` columns (`corpus --kind means`, `plot_corpus_figure(kind="means")`).

## Release v0.55.0

### Feature highlights

**A new drawing editor.** Draw a scanpath now has one canvas with its Fixations and Words tables beside it. Drag fixations, words and their boxes, or type positions and durations in the tables. To start from a recorded reading, choose Data Management → **Draw this reading** with the sample data open.

**Code for every Corpus Analysis chart.** Open **Code for this chart** under a chart to download its values with a Python and a command-line script that redraw it.

**More sample data.** The sample data now has 36 readings by four readers. Its new QA screen shows each question together with its answers, on the experiment's original image.

**Text where the reader saw it.** OneStop's text is drawn exactly where the experiment showed it. Your own Words table can do the same with the `stimulus_baseline_px` and `stimulus_center_px` columns, and Recording setup → **Colors** keeps the stimulus's text and background colors with the dataset.

**Before you update your scripts.** Many Python options and functions and some output columns have clearer names, such as `show_word_boxes` for `show_words`. Python scripts, and any script that reads those columns, need the new names, listed under Changed below. Imports of inner modules need their new place, and a `width` or `height` given to `save_figure` or `render` now sets the image's exact size. Links, settings files and the renamed command-line flags still work with the old names. The built-in Example study is gone, with its `--example` flags; the sample data takes its place.

**A new license.** Scanpath Studio is now under the GNU General Public License, version 3 (GPL-3.0-only). Version 0.54.0 and earlier stay available under MIT. The app's own code inside the files you export, such as HTML replays, can be shared under any terms. If you use the app in your research, we ask that you acknowledge it in any resulting publication; Help → About & citation has the citation.

### Added

- The desktop app includes the license texts of the libraries inside it, in its `licenses` folder.
- A Words table can say how high on the screen each line of text stood, in a `stimulus_baseline_px` column, and the text is drawn there; OneStop declares it, so its exported Words tables have the column too.
- Record the text and background colors of the stimulus with a dataset, under Recording setup → Colors when you add or edit it, and its figures open in them. The form also says when to use stimulus images instead.
- The sample data has a QA screen that shows each question together with its answers, as the reader met them, beside the separate Questions and Answers screens; a combined_screen column marks it in the tables, and Corpus Analysis and the dataset counts leave it out, since its fixations are on those two screens too.
- The sample data has two more OneStop readers on six more paragraphs (36 readings in all), one shown the question before the paragraph and one not; an installed copy downloads the new sample data (about 13 MB) the next time it opens it.
- A Words table can say where the middle of each word's letters was, in a `stimulus_center_px` column, and the word is drawn there; OneStop declares it, so its exported Words tables have the column too.
- Drawing editor: words can be moved and their boxes resized, by dragging them in Select & move or by their edges in the table (`word_boxes` in `build_authored_scanpath` and in draft files and links, which older versions cannot read).
- Download Python and command-line scripts with the data to redraw any Corpus Analysis chart, including per-trial trends.

### Changed

- Scanpath Studio is now licensed under the GNU General Public License, version 3 (GPL-3.0-only), instead of MIT. Its own code in the files you export, HTML replays included, can be shared under any terms. Version 0.54.0 and earlier stay available under MIT.
- The README, the documentation's About page and Help → About & citation → Citation ask you to acknowledge Scanpath Studio in any resulting publication.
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

- The Slice line-assignment method is credited to its paper, Glandorf & Schroeder (2021).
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

[Browse earlier releases on GitHub](https://github.com/lacclab/scanpath-studio/releases)
