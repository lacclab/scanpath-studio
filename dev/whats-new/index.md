# What's new

## In development

### Added

- The screen view's axis limits can be set by hand (Figure → Screen & framing → Axis range), instead of the whole screen or the crop to the data, on every surface: `x_range` / `y_range` in a link, a settings file and Python, `--x-range` / `--y-range` on the command line.
- The replay can keep only the last few fixations before the current one (Playback settings → Fixation trail), with their numbers and saccades, on every surface: `trail_fixations` / `trail_length` in a link, a settings file and Python, `--trail-fixations` / `--trail-length` on the command line.
- Corpus Analysis charts have a Chart layout (height, font and text color, chart and axis titles with the y title beside the axis or above the plot, ticks, axis ranges or a word window, legend placement, dot and range-line sizes), saved in the analysis recipe so `scanpath-studio recipe --figure`, `scanpath-studio corpus --recipe` and `api.plot_analysis_recipe` redraw the chart; `plot_corpus_figure` and `scanpath-studio corpus` take the same options.
- Groups → Overlaid word profiles draws both groups' word profiles along one text with their spread bands, and its recipe replays the table; split groups can be given their own names (Group A name, Group B name), which charts, tables and recipes use.
- Charts in the Scanpath View take your own axis titles (or none), a vertical title above the plot, a tick step and suffix and a fixed axis range, and every figure takes an axis and legend text color, in the app, links, settings files, `render` and the API.
- When adding or editing a dataset, you can copy another dataset's column mapping while keeping your recording setup and other settings.

### Changed

- On position-over-time charts the fixation sequence line is now a staircase: flat for each fixation's duration, then a jump to the next fixation, as in the eye-tracking literature.

### Fixed

- Compare trials draws every reading's text under the scanpaths, so text or redaction blocks no longer cover fixations, in the overlay and in side-by-side and stacked panels. Exported figure layers are listed in the same bottom-to-top order.
- Exported PDF figures in Calibri or Carlito keep words such as "time" and "Position" searchable and copyable.
- Corpus group names drawn in their series colors above the plot now sit on the y title's row with room for every name, and move up a row instead of running into the title.
- Fixations tables that hold more than fixations load their fixations only: map **Event type** (found on its own for Tobii Pro Lab, SMI BeGaze and GazePlotter exports) and saccade, blink and sample rows are left out, and a fixation exported as one row per gaze sample is read once. A Fixations column named exactly `timestamp` is now proposed as the start time.
- Gazepoint exports keep every fixation: the `USER` marker column is no longer read as the participant, which left out every row when it was empty, and gaze sample times under `TIME(…)` are read in seconds.
- Pupil Cloud fixation exports find their trial in `section id`, so they load without mapping it by hand.

## Release v0.53.0

### Feature highlights

**Follow the word as someone reads.** In Playback, turn on **Highlight** next to **Current word**. An outline marks the word assigned to each fixation, while the dot stays where the eye landed. The outline clears as soon as the fixation ends. To follow the words alone, hide Fixations and Saccades.

**Mark a phrase across readers.** In Full mode, select consecutive rows in the AOIs table and choose **Mark as phrase**. Name a phrase like “two paw prints” once. The underline stays on the static plot when you switch to another reader on the same screen of the passage. Marks last for the session.

**Give the plot more room.** Choose **Hide** beside Plot controls. You can still switch trials. Choose **Show** to bring the controls back with your settings intact.

### Added

- Hide Plot controls to give the reading more room while keeping trial navigation available.
- Playback can highlight each fixation’s word and clear the highlight between fixations. The online scanpath example uses the app’s zoom controls.
- In Full mode, mark consecutive words in the AOI table or Stimulus & context. Select a saved phrase or a highlighted span from Word highlights to see its rows. The underline follows the same passage across readers in this session.

### Changed

- When a control changes, the app updates screen reader labels only in that part of the page. Buttons that contain just an icon keep their accessible name.
- `scanpath-studio version` and `scanpath-studio --version` start faster by loading only the code that identifies the installed build.
- Heatmap help explains how to return to your saved settings during playback. If a filename pattern is invalid, the error message suggests a fix and includes the original error.
- MP4 export sends frames to the encoder as they are drawn, so a long replay no longer holds all of its temporary PNGs in memory.

### Fixed

- The interaction benchmark now treats scaled recordings like imported datasets when timing trial changes.

[Browse earlier releases on GitHub](https://github.com/lacclab/scanpath-studio/releases)
