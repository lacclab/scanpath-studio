# What's new

## In development

### Added

- MECO, the Multilingual Eye-movement Corpus, can be opened as a public dataset, starting with the two waves of MECO L2: 1,205 participants, most reading in their second language, and all reading the same 12 English texts. It shows the recorded fixations without the text, because MECO publishes no word positions (`load_meco`, `render --meco` with `--meco-release`, `cite --corpus meco` or `meco_l2_wave2`).
- Comparisons can draw the selected trial as the grid's first panel, beside the trials that match it: tick **Show selected trial**, or use `match_selected=1` in a link, `scanpath-studio open --match-selected` or `app_link(match_selected=True)`.
- Export many trials' replays as videos: under Export bundle, choose MP4 or GIF for a video of each trial in the ZIP, made with your Playback settings. Also `ExportOptions(include_mp4=True)` and `scanpath-studio export --formats mp4`.

### Fixed

- A fixations table whose true/false column, such as a blink flag, is empty in every row no longer fails to load.
- Overlay in Comparisons keeps the text at its true size when the plot is cropped to it, instead of drawing it too large with its words running together, and so does Compare when long names wrap its legend.
- A compared reading from another dataset without a Words table is now labeled with its text, as the first reading is.
- Share → Code → Open it in the app now restores the same view as a shared link, including compared readings, screens, labels, layout, title, caption and font.

## Release v0.55.2

### Feature highlights

**A spotlight on the current gaze.** In a replay, tick Playback settings → Current gaze → Spotlight → **Shade the rest** to shade the whole screen except a circle around where the reader is looking. The rest of the Playback settings menu is now sorted into groups.

**Arrows at the end of each saccade.** Under Saccades, tick **Direction arrows**, then set Line and arrow appearance → Arrows → **Position** to **End**. Each arrow then touches the fixation that the saccade lands on.

**Charts without error bars.** In Corpus Analysis, set **Spread** or **Error bars** to **None** to draw the values alone.

**New places and names.** Saved figures are now under Scanpath View → **Export**, and Data Management → **Dataset library** shows what is saved and how much space it takes. The Animation preset is called **Replay**, and Favorite is called **Star**. Links and settings files work as before, but a script that reads the `favorite` column of an annotations table needs the new name, `star`.

### Added

- The replay can shade the whole screen except a circle around the current gaze (Playback settings → Current gaze → Spotlight), on every surface: `gaze_spotlight`, `spotlight_size` and `spotlight_shade` in a link and in Python, `--gaze-spotlight`, `--spotlight-size` and `--spotlight-shade` on the command line.
- Direction arrows can sit at the end of each saccade, touching the fixation it lands on, instead of at its middle: Saccades → Line and arrow appearance → Arrows → Position, `render --saccade-arrow-position end`, `saccade_arrow_position="End"` in Python.
- In Corpus Analysis, Spread and Error bars can be set to None, which draws a chart without its band or error bars, and Group trend and Fixation duration over time have a Spread menu.

### Changed

- The Playback settings menu is grouped (current gaze, earlier fixations, raw gaze, timing), and each tick box shares its row with its amount, which is grayed while the box is off.
- Data Management has two tabs: the Dataset library now also shows the space each dataset takes on this computer, deletes a public dataset's download from its row (all of OneStop's at once, or one reading regime), and says under the table whether your work is saved, in place of the separate Saved work tab.
- The import form's Fixations, Words and Raw gaze rows no longer explain what a row of the table is; until a file is in, they say only what the table needs.
- Saved figures moved from Data Management to Scanpath View → Export, under Prepare figure for export; the list shows a figure as soon as you save it, and opens without a dataset too.
- The Animation preset is now called Replay, and Favorite on a trial is now Star. Share links and settings files are unchanged. A saved replay's file name starts with `replay_` instead of `animation_`. An annotations table (`read_annotations`, a CSV export) names its column `star` instead of `favorite`; tables with a `favorite` column can still be imported.

[Browse earlier releases on GitHub](https://github.com/lacclab/scanpath-studio/releases)
