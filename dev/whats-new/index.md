# What's new

## In development

### Added

- Hide Plot controls to give the reading more room while keeping trial navigation available.
- Playback can highlight each fixation’s word and clear the highlight between fixations. The online scanpath example uses the app’s zoom controls.
- In Full mode, mark consecutive words in the AOI table or Stimulus & context. Select a saved phrase or a highlighted span from Word highlights to see its rows. The underline follows the same passage across readers in this session.

### Changed

- When a control changes, the app updates screen reader labels in that part of the page and keeps a lone icon available to name its button.
- The version command and --version start faster by loading only the code that identifies the installed build.
- Heatmap help explains how to return to the saved settings during playback. Filename pattern errors suggest a repair and keep the original diagnostic.
- MP4 export sends frames to the encoder as they are drawn, so a long replay no longer holds all of its temporary PNGs in memory.

### Fixed

- The interaction benchmark now treats scaled recordings like imported datasets when timing trial changes.

## Release v0.52.0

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

[Browse earlier releases on GitHub](https://github.com/lacclab/scanpath-studio/releases)
