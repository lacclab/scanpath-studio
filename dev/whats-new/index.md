# What's new

## In development

### Added

- The replay can shade the whole screen except a circle around the current gaze (Playback settings → Current gaze → Spotlight), on every surface: `gaze_spotlight`, `spotlight_size` and `spotlight_shade` in a link and in Python, `--gaze-spotlight`, `--spotlight-size` and `--spotlight-shade` on the command line.
- Direction arrows can sit at the end of each saccade, touching the fixation it lands on, instead of at its middle: Saccades → Line and arrow appearance → Arrows → Position, `render --saccade-arrow-position end`, `saccade_arrow_position="End"` in Python.
- In Corpus Analysis, Spread and Error bars can be set to None, which draws a chart without its band or error bars, and Group trend and Fixation duration over time have a Spread menu

### Changed

- The Playback settings menu is grouped (current gaze, earlier fixations, raw gaze, timing), and each tick box shares its row with its amount, which is grayed while the box is off
- Data Management has two tabs: the Dataset library now also shows the space each dataset takes on this computer, deletes a public dataset's download from its row (all of OneStop's at once, or one reading regime), and says under the table whether your work is saved, in place of the separate Saved work tab.
- The import form's Fixations, Words and Raw gaze rows no longer explain what a row of the table is; until a file is in, they say only what the table needs.
- Saved figures moved from Data Management to Scanpath View → Export, under Prepare figure for export; the list shows a figure as soon as you save it, and opens without a dataset too.
- The Animation preset is now called Replay, and Favorite on a trial is now Star. Share links and settings files are unchanged. A saved replay's file name starts with `replay_` instead of `animation_`. An annotations table (`read_annotations`, a CSV export) names its column `star` instead of `favorite`; tables with a `favorite` column can still be imported.

## Release v0.55.1

### Feature highlights

**Every text or participant on one chart.** Under Corpus Analysis → **Texts** or **Participants**, set **Show** to **All texts** or **All participants** to see the whole corpus side by side, from the lowest value to the highest.

**The words of all texts together.** In a text's word profile, choose Chart settings → View → **Measure vs feature** and set **Words of** to **All texts**. Set Chart settings → **Line** to **Mean** to draw the mean along the feature.

**Bars for two groups.** Under **Groups**, set Chart settings → Chart to **Bars** to compare two means with SEM or SD error bars.

### Added

- Texts, Participants and Text characteristics in Corpus Analysis can show every text or participant side by side, from the lowest value to the highest, with **Show** (`corpus --kind ranked`, `plot_corpus_figure(kind="ranked")`).
- Measure vs feature can plot the words of all texts together, draw the mean along the feature instead of a straight trend, and spread the overlapping dots of a whole-number feature sideways (`--feature-line`, `--feature-jitter`). Version 0.55.0 and earlier can't redraw recipes saved from Measure vs feature with a numeric feature, from an all-texts or all-participants chart, or from the group bars.
- Group means & difference can draw bars with SEM or SD error bars, has a Chart layout panel, and its CSV gained `sd` and `sem` columns (`corpus --kind means`, `plot_corpus_figure(kind="means")`).

[Browse earlier releases on GitHub](https://github.com/lacclab/scanpath-studio/releases)
