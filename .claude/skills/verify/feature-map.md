# Feature map — what a user does, and what they should see

The `/verify` skill's guide and rubric: each feature from the user's side, where
it lives, the key a test or a link drives it by, and what counts as working.
Keys are the wire format (`session_keys.py`): link params and settings-file
names keep their released spelling, and a renamed session key keeps its old
name in `session_keys.LEGACY_SESSION_KEYS`. Add a row when a feature lands; fix
a row when a check here turned out to be wrong.

## Header and views

| Feature | Where | Drive it by | Works when |
| --- | --- | --- | --- |
| Three views | Header: Scanpath View · Corpus Analysis · Data Management | `main_nav` session key (`constants._VIEW_*`) | Each draws with no exception and no "this is a bug" note |
| Essentials / Full | Header switch | `?ui=essentials\|full` (first run only) | Full shows every rail section; Essentials hides Full-only containers by CSS but keeps their widgets' values. Share never writes `ui` |
| Task guides | Help → Task guides | Expand a task, then start or exit the walkthrough | The written steps open with any data. Eligible actions respect the current mode or offer Open in Full. Exit restores the starting view and mode. |
| First visit and import | Scanpath · import wizard | Take a quick tour, Import my data, Setup help → Show setup guide | The figure and import fields work immediately. In Essentials the sample replays on its own; the quick tour and setup guide start on request. |
| Troubleshooting & feedback | Help menu or a feedback bookmark | Open an answer, then Report a bug | Short answers work offline. Questions open Q&A, suggestions open Ideas, and the bug report offers copyable diagnostics. |
| About & citation | Help menu | Open Citation and App details | Citation gives APA and BibTeX. App details identifies local or server storage and opens support and Debug. |
| Stable / Dev | Help → Documentation · About & citation → App details | Follow Documentation or What's new | Both open the matching docs edition. Dev includes unreleased changes. |

## Scanpath view

| Feature | Where | Drive it by | Works when |
| --- | --- | --- | --- |
| Prepare publication figure | Scanpath → Export → Prepare figure for export | `?prepare=1`, `render --sample -o reading.publication.json`, `publication_figure` | Download the current PNG, then open Label events, pin a fixation, save and reopen the editable file. Under Print settings, choose 85 mm and 300 dpi. The PNG and TIFF are 1,004 px wide and the SVG declares 85 mm. |
| Pick a reading | Above the plot | `single_participant`, `single_trial_id` | The plot, title and chips follow; a share link reopens the same reading |
| Data panel | ◧ button at the end of the trial row | `single_data_panel` (`Off` / `Fixations` / `AOIs`), `?data_panel=fixations\|aois` | A row click rings its marker or word box in the static figure; a click on a marker or box selects and scrolls to its row. Animate / Compare show the table with a note, no ring. PNG/SVG exports never show the ring |
| Trial filter status | Under the trial picker, and a dot on the funnel | `filter_*` keys (e.g. `filter_participants`) | While a filter is on: *Filtered: 12 of 24 trials · …* names the filters, the funnel carries a dot, and **Clear filters** resets them (`trial_filter_scope_clear`); after it, stepping trials does not bring a filter back, and reopening the funnel to pick it again applies it. Turning a filter on keeps the funnel's popover open. |
| Keyboard shortcuts | Scanpath page, trial arrows, replay timeline | Left / Right, Shift + Left / Right, Space, Home / End | Page arrows step trials, Shift + arrows step B, and the replay timeline steps frames and toggles playback. Typing in the picker leaves the trial alone. |
| Fixation charts | Full → Axes → Axis layout | `global_x_field`, `global_y_field` | Index ticks are integers. Elapsed seconds stay relative to the complete reading. Screen Y increases downward. Raw samples appear only on supported coordinates. |
| Reversed chart axes | Full → Axes → Reverse horizontal / vertical axis | `global_reverse_x_axis`, `global_reverse_y_axis` | Flips a chart axis from its usual direction (`reverse_x` / `reverse_y` link params, `--reverse-x` / `--reverse-y`, `reverse_x_axis` / `reverse_y_axis`). Greyed on the screen view and in the replay. |
| The spatial plot | Centre | — (drawn by `tabs._render_true_scale_chart`) | Word labels keep their px size at any column width; never `st.plotly_chart` |
| Declared font weight | Spatial plot's word labels | A Words column `stimulus_font_weight` (`700` / `bold`); the demo's Title screen (`l37_273`, `2_2_1_Adv`, screen Title) | The Title labels draw bold over the bold image and every other screen regular; `render --sample --screen Title` and `plot_scanpath` draw the Title labels at weight 700 |
| Fixations | Full → Layers → **Fixations** | `global_show_fixations` + its popover's `global_*` keys | Markers sized by duration; colour-by / scale / range honoured |
| Declared time unit | Import screen → a Fixations **Duration** / **Timestamp** (or Raw gaze **Timestamp**) column → the unit box under it; `fix_schema={"duration_unit": "s", …}` on `api.load_scanpath_data`; `render --fix-schema '{"duration_unit": "s", …}'` | `col_map_fix_duration_unit`, `col_map_fix_timestamp_unit`, `col_map_raw_gaze_timestamp_unit` | The box reads "In milliseconds (from the header)" by default; picking **In seconds** turns `0.12` into `120 ms` in the preview and the loaded data. An unknown unit is refused with the list of units |
| Within-word placement | Import screen → Fixations → **Landing letter** / **Landing offset (px)** with Word ID and no X/Y; `fix_schema={"landing_letter": …}`; `render --fix-schema` | `col_map_fix_landing_letter`, `col_map_fix_landing_offset` | Each AOI-only fixation sits over its letter (counted from the right in RTL) or at its offset instead of the box centre; a blank/out-of-word value falls back to the centre with a load warning; recorded X/Y win |
| Fixations without durations | Import a Fixations table with no Duration column (leave **Duration (ms)** empty), or `api.load_scanpath_data` / `render` with no `duration` in the schema | — | Loads without a blocker; markers one middle size and no size key; heatmap counts fixations and its Measure menu is greyed with the reason; replay paces 250 ms per fixation; duration measures and reading time empty, counts/skips/regressions/landing filled. In Compare, a timed A beside an untimed B counts fixations on both heatmaps |
| Saccades | Full → Layers → **Saccades** | `global_show_saccades` | One trace with `None` separators; arrows, colour, style, width |
| Recorded saccades | Full → Layers → **Saccades** → **Source** (only for fixations that carry `NEXT_SAC_START_X` / `next_saccade_*` columns) | `global_saccade_source` (`saccade_source=Recorded`, `--saccade-source recorded`, `saccade_source="Recorded"`; Derived is the default) | Recorded lines (static figure and Compare) start and end off the fixation centres, where the tracker put them, and follow Snap to line; Derived draws fixation to fixation. The derived analysis table (experimental) adds `recorded_*` columns. Without the columns the row is absent and the figure draws the derived lines |
| Stimulus image | Full → Layers → **Stimulus** | `global_show_stimulus` | Page image behind the words at its offset / scale / opacity |
| Demo screens | Bundled demo → **Screen** picker, any trial | `?source=demo&trial_id=…&screen=Answers&show_stimulus_image=1` | Each of a demo trial's screens (Title on an article's first paragraph, Question_Preview, Paragraph, Questions, Answers, Feedback) draws the experiment's own image with every word's text inside its box; a demo link naming no screen opens the Paragraph |
| Word underlines | Full → Layers → Stimulus → Word highlights → Style → Underline | `global_critical_span_style` | Each flagged word has its own underline in the text color. |
| Word boxes | Full → Layers → **Word boxes** | `global_show_words` | Boxes exactly as the data gave them (`x .. x + width`) |
| Heatmap | Full → Layers → **Heatmap** | `global_show_heatmap` | Word-level shading on its own colour bar |
| Raw gaze | Full → Layers → **Raw gaze** | `global_show_raw_gaze` | Samples drawn; on by default when raw gaze is the only table. In Playback, switch between Current point, Trail and Full history. Check hold during gaps, fading, sample and fixation steps, and exact export with Sampled preview on. |
| Raw gaze legend | Full → Layers → **Raw gaze** menu → **Legend** | `global_show_raw_gaze_legend` | Off by default; on, the static figure and the replay name the samples. In Playback the entry must stay through a blink. |
| Filters & highlights | Full → Layers → **Filters & highlights** | its popover's keys | Active marks a filtered or highlighted reading; the fixation range slices the trail |
| Figure | Full → Figure | `global_legend_<kind>_*`, title and framing keys | Open each named menu. A title, framing change and legend position reach the plot. |
| Sample charts | Full → Axes → Axis layout | `global_x_field`, `global_y_field`, `global_show_raw_gaze` | Pupil and position presets draw samples against the recorded clock or sample number. A screen covered only by samples is selectable and exportable. |
| Saccades-only replay | Animation → Full → **Fixations** off, **Saccades** on | `global_show_fixations`, `global_show_saccades` | Lines appear as the reading reaches each fixation. Direction arrows follow their lines. |
| Growing and fading replay | Playback settings → Current fixation · Earlier fixations | `global_grow_fixations`, `global_fade_fixations`, `global_grow_start`, `global_fade_opacity` | In the replay the current fixation starts small and reaches full size over its own duration, and earlier fixations, their numbers and the saccades are drawn faded (`anim_grow_fixations` / `anim_fade_fixations` link params, `--grow-fixations` / `--fade-fixations`, `grow_fixations` / `fade_fixations`). Both off leaves the replay unchanged. |
| Animation | Animation tile or the Playback switch beside Playback settings | `single_animate` | Switch from a custom figure to the replay and back in either mode. Its axes and layers come back. |
| Gaze over time and Custom | Third row of Plot controls | `viz_view_gaze_over_time`, `viz_view_custom`, `global_x_field`, `global_y_field` | Plot elapsed seconds against horizontal position, visit another view, then restore the last manual design with Custom. |
| Views and Palette | Top of Plot controls | `viz_view_*`, `global_palette` | Both modes show Presets and Palette tiles. Full has My presets between them. The replay tile and Playback switch control the same replay. |
| Find a setting | Full → Find a setting | `plot_setting_finder` | Search for a legend position, axis field or frame limit and reach its editable controls. The current figure and Undo history stay in place. |
| Comparison charts and span borders | Full → Axes → Axis layout, Stimulus → Highlight words | `global_x_field`, `global_show_fixations`, `single_fix_range`, `single_compare_stimulus` | Overlay draws both readings on one pair of axes; split panels share their ranges. Saccades join each reading in order on any chart, also with markers hidden. A co-replay with stimulus B outlines B’s selected words. |
| Compare readings | Below the palette tiles | `single_compare_toggle`, `single_compare_layout`, `?compare=` | Overlay / side by side / stacked; B from another dataset resolves to side by side on unequal canvases when an axis is screen X or Y. A word-axis overlay of two texts warns under the figure. B's Trial list holds every reading any of its tables has; one without fixations draws its words and samples, with a note under the figure. |
| Compare up to four scanpaths | Compare → **Add scanpath C / D** under B's row | `?compare2=` / `cmp2_screen` / `cmp2_source` (and `3`), settings file `compare_extras` (under `selection`), `extra_scanpaths=` / `CompareScanpath`, `render --compare-extra P:T` (+ `--compare-extra-screen`) | C (green) and D (purple) join A and B: one trace each on an overlay, one panel each side by side or stacked, and on one clock with `--animate`. `--print-code` writes them back. |
| Compare C and D settings | Fixations / Saccades menus (groups Scanpath C, D), Filters & highlights → **Reading C / D** tabs | `cmp2_fix_color`, `cmp3_saccade_style`, `single_compare2_fix_range`, `cmp_c_fixclass_short_mode`, `fix_index_range_c`, `--style-c`, `--fixation-flags-c`, `--saccade-classes-c`, `--fix-index-range-c`, `CompareScanpath(style=, fix_index_range=, fixation_flags=)` | C and D keep their own colours, line style, label pattern, fixation filters and index window on every layout and in the replay; the link, settings file and copied code carry them, and they travel only with their reading. |
| Fixation index | Rail → Fixations popover | `global_show_order`, `global_order_label_position` | Numbers above / inside / below each fixation, on every builder |
| Undo and Redo | Full → foot of Plot controls, beside Reset | `viz_undo`, `viz_redo` | Undo a confirmed reset, redo it, then undo and edit again on the current reading |
| Comparisons grid on chart axes | Comparisons tab, with Axes set to a reading chart | `multi_gen_col`, `global_x_field`, `global_y_field` | Pick Fixation order by Word ID, open Comparisons and match on text: every panel is a chart, one horizontal range per page, landscape cells. A frame without either field falls back to screen X and Y. |
| Comparisons overlay | Comparisons tab, View → Overlay | `multi_view`, `?match_view=overlay` (beside `?match=`), `multi_gen_col`, `global_x_field`, `global_y_field` | Match on text and pick Overlay: one figure with the selected trial in black and each match in its own colour, the legend and the chip table's rows naming them. On screen axes with readings of different texts it says so and shows the grid. |
| Comparisons link | Comparisons subtab → Match field; Share → Link | `?match=same_text\|same_participant\|<column>`, `open --match`, `app_link(match=)` (`multi_gen_col`) | A link opens Full on Comparisons with that field chosen (`ui=essentials` says to switch to Full). A field the dataset lacks is ignored with a notice. Share → Link copied after Comparisons carries it; after another subtab it does not |
| Fold Presets / Palette / Modes / Customize | Chevron beside each rail label | `rail_view_fold`, `rail_palette_fold`, `rail_modes_fold`, `rail_customize_fold` (`_rail_folded_sections`, kept in the `sps_rail_folded` cookie) | Fold, reload the page: still folded; tiles hidden, the label names the current pick (a saved design by name); unfold restores them |

### Subtabs under the plot

Annotations, Stimulus & context and Comparisons are absent in Essentials.

| Subtab | Works when |
| --- | --- |
| Annotations | Favourite / tag / note a reading; it survives a dataset switch and comes back |
| Stimulus & context | The text and its metadata for the reading |
| Comparisons | Full only; NLD similarity scores only with `SCANPATH_EXPERIMENTAL=1` |
| Line assignment | Experimental only |
| Export | Figures + tables for the filtered trials; every file carries the citation |
| Smaller PNG files | Build a PNG bundle with separate layers at the same scale with the toggle off and on, and run `render -o a.png --separable-layers` with and without `--compact-png` (`save_figure` / `save_figure_layers` take `compact_png=True`). The compact files preserve the decoded pixels, dpi and embedded citation. |
| Replay as GIF or MP4 | Export → Current figure on a replay at Resolution 0.5× with Frame cap on; `render --sample --animate -o replay.gif --scale 0.5 --frame-cap 12`; `save_figure(replay, "replay.mp4", frame_cap=12)`. Each file plays the whole reading in the capped frames and carries the citation (the GIF's comment, the MP4's tags). A static figure to `.gif` is refused. |
| Large export download | Download a bundle over 32 MiB, open the ZIP and check its figures against `index.csv`. A browser with service workers disabled offers numbered parts that join into the same ZIP. |
| Export retry | Fail one layer format and one whole layer set in a multi-reading bundle. Retry lists just the remaining failures in `index.csv` and preserves the contents and names of every successful file. |
| Share → Link / Code / File | The link reopens both readings from uploads or locally available public corpora. Missing B leaves A open with recovery instructions. The code reproduces the figure (`test_render_every_option`) and the settings file restores it. Python `figure_from_settings` and CLI `render --settings FILE` reproduce the saved figure against the supplied data (`test_render_saved_settings`). |

## Corpus Analysis

| Feature | Works when |
| --- | --- |
| Corpus overview | Check the landing chart has no preselected record. Switch between Texts, Participants and Groups. Select a participant outside the top 12 and find their marked point. Open a skip-rate profile to see its percentage and word counts. Return with Back to participants. Open Table and downloads and check that the recipe reproduces the full summary CSV in its original units. |
| Group comparisons | Open Groups to see both group means. Turn comparison off, edit the first group, then turn it on and check that group A carries over. Clear either side of a field split to get a prompt, then choose a new value to restore the results. |
| Measures from the dataset | Only the measures the dataset brought (`measure_*` fields); a notice and greyed sections without one |
| Recipe download | The Cohort profile and Difference word profile recipes reproduce the downloaded CSV with the original source files and selections |
| Study revision | Inspect a word with an unmeasured reading, compare two snapshots after a source correction, and find the participant and reading that changed |
| Participant contrast | An unpaired reader appears in the CSV and the mean difference uses only complete pairs |

## Data Management

| Feature | Works when |
| --- | --- |
| ➕ Add dataset wizard | Upload → map columns → validate → the dataset opens; `*` fields block only when missing |
| Leaving the wizard | Before any upload it lists the accepted formats and size limit. Upload a Fixations table, then ✕ Cancel → Discard and leave: the prompt names the uploaded files and the bundled demo loads again, mapping included. With nothing uploaded the prompt says what you filled in won't be kept. |
| Draw a scanpath | Draw word 1 → word 3 → word 1, change the last duration, preview, save and reopen by name. The draft and Share code reproduce the three visits. |
| ✏️ Edit dataset | A change re-normalizes and keeps the column-name map. On a dataset added from files (➕ Add dataset, `add_dataset` with paths or `scanpath-studio add`) with a column neither mapped nor kept, that column is offered; mapping it previews now → after, and saving reads it from the copy of the files, a zero-padded ID keeping its zeros — also after a relaunch, which leaves the copy on disk until the editor opens. Saving the untouched editor, or one with only the recording setup changed, keeps the stored frames themselves and changes no name or mapping. Share → Link, Share → Code and the settings file are the same with and without the copy. A screen saved as an estimate offers Re-estimate with no size; nothing is read until it is clicked, and an estimate that matches the current screen says so |
| Empty annotations | Data → Current dataset → Annotations on a dataset with none: Full shows **Open Scanpath → Annotations**, which lands on that subtab. |
| Data page links | The table button beside the dataset picker (Scanpath and Corpus Analysis) opens Data → Current dataset → **Tables**; Full → Annotations subtab → *Data Management → Annotations* opens the **Annotations** panel. |
| Current dataset | Overview counts the filtered trials. Averages and table coverage describe the same selection. A recording row jumps to its table on a page with all six tables. Data checks (experimental) cover the whole dataset even when the filters leave zero trials. |
| Sample data download | From an install without the sample data (a fresh data home, `SCANPATH_STUDIO_DATA_HOME`), the app starts at once on a *Bundled demo isn't here yet* panel with **Download now** and no tour offer; the library row reads *Needs download*. One click downloads and opens the demo, which then offers the tour; `render --sample` and `load_sample_data()` download on first use with progress on stderr, and a second run makes no request. A tampered or missing archive is refused with what to do |
| Dataset library | Search or filter by source, sort, and open a dataset. Opening another dataset with unsaved edits offers to keep or discard the draft. Renaming an upload preserves its annotations, saved selection and comparison identity. |
| Saved work | Local recovery and downloaded corpora are accessible even when the current dataset fails to load. |
| Mapping recovery | Upload a Fixations table with an unrecognized duration, press Add dataset, activate the blocker with Enter, and map a seconds column. The duration picker receives focus and shows two converted values. |
| Dataset credit | Credit an unpublished lab dataset and a second comparison dataset. The saved README identifies which supplies the exported trials and BibTeX contains both references. |
| Texts table | On the demo, each text lists every screen once, except Answers (and Feedback where a reader answered wrong): one copy per reader, marked *seen by*, with the *Differs by reader* column naming them. |
| Metadata tables | Their columns appear as trial filters, chips and in the export bundle |
| Data checks (experimental: `SCANPATH_EXPERIMENTAL=1`) | Each check that found rows says how many, where, and what happens to them. With the flag off the panel, `check` and `check_data_health` are gone, and the Scanpath view's notice still shows without its link |
| Run sheet | A missing planned reading, a raw-gaze-only reading and a planned omission have separate outcomes |
| Reviewer notes | A disputed screen note can be inspected before import and independent edits in two local sessions survive reopening |

## Headless surfaces

| Surface | Smoke check |
| --- | --- |
| Hand-drawn samples | Select the English or Hebrew sample. Open Data Management → Edit drawing, move a fixation and save. Each text and its fixations follow its reading direction. |
| Coauthor handoff | Copy the packaged Canal example into an empty folder. Its documented commands reproduce a specific reading and the original two-reader result CSV checksum. |
| Input counts | Check a header-only and an all-unkeyed fixation file with `--json-report`. The findings-only `--json` still returns a list. |
| Cohort recipe | `recipe profile.recipe.json --sample -o profile.csv` reproduces the CSV downloaded for a demo Per text cohort profile |
| CLI | `scanpath-studio render --sample -o out.html` writes a figure; `--list-trials` lists 24 |
| Add a dataset from a script | With `SCANPATH_STUDIO_STATE_DIR` set to a scratch folder, `add_dataset("Pilot 3", words, fixations)` or `scanpath-studio add`, then launch the app on that folder: it opens on *Pilot 3* and draws its first reading. Adding the same name again fails unless `--replace`, which keeps its annotations and setup. `remove_dataset` / `scanpath-studio remove` then takes it off the list, and the next launch opens on the default dataset with no saved key naming it. |
| Annotations from a script | With `SCANPATH_STUDIO_STATE_DIR` set to a scratch folder and a dataset added there, `write_annotations("Pilot 3", frame)` or `scanpath-studio annotations import "Pilot 3" flags.csv`, then launch the app on that folder: The tag is offered under the trial filters' *With any of these tags*, filtering by it leaves exactly the tagged readings, and the trial's Annotations panel shows it. Readings the dataset lacks are listed and not written. `read_annotations` / `annotations export` give back what the app saved (`.json` is the app's own export). The same works on a built-in or public dataset by its listed name (`write_annotations("Bundled demo", …)`): the demo's readings are checked; a public corpus's are written unchecked |
| Open the app on a reading from a script | `api.app_link("Pilot 3", p, t, show_heatmap=True)` returns `http://localhost:8501/?dataset=Pilot+3&participant=…&trial_id=…&show_heatmap=1…`; `scanpath-studio open "Pilot 3" -p P -t T --heatmap --print` prints the same link, and without `--print` opens it in a running app or starts one. Opened (with the dataset added on a scratch `SCANPATH_STUDIO_STATE_DIR`), the app shows *Pilot 3* at that reading with the heatmap on. A render-only flag (`--sample`, `--stimulus-image`) or `background_image=` is refused by name. |
| API | `load_sample_data()` → `plot_scanpath(..., participant=, trial=)` → `save_figure` |
| Export bundle from a script | `export_bundle(words, fixations, "b.zip", options=ExportOptions(include_png=False, include_svg=False, include_html=True, include_fixations=True, scope=OneParticipant("l7_183"), screens=("Paragraph",), dataset_name="Bundled demo"))` and `scanpath-studio export --sample -o b.zip --formats html --tables fixations -p l7_183 --screens Paragraph` write the same ZIP: the reader's twelve paragraphs, a figure, settings file and fixations table each, with `index.csv`, and `README.md` and `CITATION.bib` citing OneStop. The app's Export bundle with those choices lists the same files and identical tables. A scope or screen no trial matches is refused and writes nothing. |
| EyeLink import (experimental) | With `SCANPATH_EXPERIMENTAL=1` and `SCANPATH_STUDIO_STATE_DIR` on a scratch folder, `scanpath-studio import-eyelink EXPERIMENT_DIR --study-dir STUDY --add "Pilot EL"` prints `[n/N] <participant> ok` per recording and `Imported A, skipped S, failed F → STUDY` (exit 1 if any failed), then adds the dataset. A re-run prints `skipped` for unchanged recordings. `render --eyelink-study STUDY -p P -t T --screen S -o out.html` draws that screen on the tracker's display. Without the env var the command is absent from `--help` and refused (exit 2), and `render --help` lacks `--eyelink-study`. |
