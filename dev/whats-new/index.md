# What's new

## In development

### Added

- Open a reading from a word profile to see the word highlighted on the scanpath.
- View participant fixation charts without a Words table or mapped word measures.
- Public datasets that require permission can open from a folder you supply. The app leaves downloading and removing those files to you.

### Changed

- PoTeC's fixations are now drawn where they were recorded, from PoTeC's uncorrected fixation files, instead of at the center of the character they landed on. Each still counts for the word and line PoTeC's correction gave it, and the ones it changed are marked in *Corrected by the study*. A PoTeC folder downloaded earlier needs **Download** (or `download=True`) once more.
- Open tables from Overview, clear filters and access annotations and backups from Data Management.
- Resume or restart walkthroughs in Help, find troubleshooting steps and download the software citation.
- Registering a public dataset now exposes its Python loader and adds it to the API reference automatically.
- The guides cover opening a scanpath, checking imports, filtering trials and sharing figures from the app, Python and the command line.
- Plot and trial controls explain their scope, and fixation tooltips identify assigned words.
- Open tools from More in Essentials, restore detected stimulus fields and check which readings you annotate, compare, export or share.

### Fixed

- A word whose box covers two lines, like the three words that PoTeC's texts b3, b4 and b5 break at a line end, no longer joins those lines into one. Line colors, saccade types and drift correction now see every line of these texts.
- With saccades colored by type and their legend shown, a single trial keeps its plot and text at their true size, cropped or not. The legend lists the types in one row above the plot; as a column it took its room from the plot, and the words ran together.
- Import counts include raw gaze trials and show an unknown participant count when IDs are missing.
- Line assignment explains when no fixation has both coordinates instead of offering a grid that cannot be drawn.
- MECO keeps the lab, assigned word and assigned line in the main view. Compare warns that the default screen size may differ from the one a lab used.
- Groups and Compare reload missing public reports when they become available again and keep server paths out of error messages.
- Share uses the current Download folder when generating Python code that loads a comparison dataset.
- Word heatmaps and downloads keep missing values in place, so neighboring words line up correctly.
- When a dataset has no line numbers, the AOIs table beside the plot shows each word's line as drawn, instead of 1 for every word.

## Release v0.55.3

### Feature highlights

**Replay videos of many trials at once.** Under Scanpath View → Export → **Export bundle**, choose **MP4** or **GIF** under **Videos** to put a video of each trial's replay in the ZIP. The videos follow your Playback settings, and the panel says about how long they will take.

**The selected trial beside its matches.** Under Scanpath View → **Comparisons**, tick **Show selected trial** to draw the trial you are looking at as the first panel of the grid.

**MECO as a public dataset.** Next to Select dataset, choose **+** → **Open a public dataset** to open the two waves of MECO L2, the second-language part of the Multilingual Eye-movement Corpus: 1,205 participants who all read the same 12 English texts. MECO publishes no word positions, so the app shows the recorded fixations without the text.

**Code that reopens the whole view.** Under **Share** → Code → **Open it in the app**, the Python code and the command now open the same view as the shared link, including compared readings, labels, title and font. Settings without an argument of their own go in `link_params` in Python, or `--link-param` on the command line.

### Added

- MECO, the Multilingual Eye-movement Corpus, can be opened as a public dataset, starting with the two waves of MECO L2: 1,205 participants, most reading in their second language, and all reading the same 12 English texts. It shows the recorded fixations without the text, because MECO publishes no word positions (`load_meco`, `render --meco` with `--meco-release`, `cite --corpus meco` or `meco_l2_wave2`).
- Comparisons can draw the selected trial as the grid's first panel, beside the trials that match it: tick **Show selected trial**, or use `match_selected=1` in a link, `scanpath-studio open --match-selected` or `app_link(match_selected=True)`.
- Export many trials' replays as videos: under Export bundle, choose MP4 or GIF for a video of each trial in the ZIP, made with your Playback settings. Also `ExportOptions(include_mp4=True)` and `scanpath-studio export --formats mp4`.

### Fixed

- A fixations table whose true/false column, such as a blink flag, is empty in every row no longer fails to load.
- Overlay in Comparisons keeps the text at its true size when the plot is cropped to it, instead of drawing it too large with its words running together, and so does Compare when long names wrap its legend.
- A compared reading from another dataset without a Words table is now labeled with its text, as the first reading is.
- Share → Code → Open it in the app now restores the same view as a shared link, including compared readings, screens, labels, layout, title, caption and font.

[Browse earlier releases on GitHub](https://github.com/lacclab/scanpath-studio/releases)
