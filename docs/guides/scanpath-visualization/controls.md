---
title: "All scanpath controls"
description: "Every control on Scanpath Studio's Scanpath View and what it does: fixations, saccades, stimulus, word boxes, heatmap, raw gaze, filters and figure layout."
---

# All controls

Find every control in the :material/route: **Scanpath View**, in the order it
appears on screen. Search this page (++ctrl+f++, or
++cmd+f++ on a Mac) for what you want to change, such as *colors*,
*legends* or *axes*.

The view has two sets of controls:

- The **trial control bar**, above the plot, decides *what* you see: the
  dataset, the trial, and which trials are in the list.
- The **plot controls**, the column on the right, decide *how* it is drawn:
  each layer of the figure, its colors and sizes, and the figure as a whole.

Use the tabs under the plot to annotate the current trial, read its context,
compare trials, export a figure or share the view. For how the parts fit
together, see the [Scanpath visualization](index.md) guide.

For the corresponding Python keywords and CLI flags, use the
[figure options table](../../api.md#figure-options).

## Trial control bar

<a class="sps-ctl sps-ctl--wide" href="../../../assets/screenshots/controls/trial-row.webp" title="Open full size"><img src="../../../assets/screenshots/controls/trial-row.webp" alt="The trial control bar" loading="lazy"></a>

<a class="sps-ctl sps-ctl--menu" data-label="Trial summary menu" href="../../../assets/screenshots/controls/chips.webp" title="Open full size"><img src="../../../assets/screenshots/controls/chips.webp" alt="The trial summary menu, opened from the pencil button" loading="lazy"></a>

Use the bar above the plot to choose a dataset and step through trials.
Switch to **Full** for the trial slider, **⇅** sorting, :material/filter_alt:
filters and the trial summary. The pencil :material/edit: at the right end
of the bar edits the summary. Open the :material/left_panel_open: data panel
from the top left of the figure.

| Control | What it does |
| --- | --- |
| **Select dataset** | The dataset the view shows. |
| :material/add: → :material/draw: **Draw a scanpath** | [Draw a scanpath](../loading-data/index.md#draw-a-scanpath) with or without text. If you closed an unfinished drawing, choose **Resume drawing** here. |
| :material/add: → :material/draw: **Draw this reading** | With the **Sample data** open: edit a copy of the selected trial's paragraph and its fixations in the drawing editor. Saving creates your own dataset. |
| :material/draw: **Edit drawing** | Reopen a hand-drawn scanpath. You can also right-click **Select dataset** to open it. |
| :material/add: → :material/upload: **Import files** | Start a dataset with a Fixations, Words or Raw gaze table, or a combination of these. |
| **Select trial** | The trial to show. Click it and type to narrow the list. |
| Slider | Move through the trials in the list. |
| **◀ ▶** | The previous or next trial. You can also use ++left++ and ++right++ from the page or plot background. |
| **⇅** → **Sort trials by** | Reorder the trial list by a statistic (such as reading time), a participant, text or condition field, or a column of a metadata table you attached. |
| **⇅** → **Descending** | Reverse that order. |
| :material/filter_alt: → **Text** / **Participant** | Keep only these texts or participants. Empty keeps all. |
| :material/filter_alt: → **Eye** | For data recorded from both eyes: show **Left**, **Right** or **Both**. The choice applies to the dataset's fixations and gaze samples in every view. |
| :material/filter_alt: → *a field of your data* | Keep only trials with these values, or, for a number, in this range. |
| :material/filter_alt: → **By participant** / **By trial** / **By text** | The same, for the columns of an attached metadata table. |
| :material/filter_alt: → **Starred trials only** | Keep readings starred under **Whole trial**. To find individual screens, open **Data Management → Annotations** and choose **Starred screens only**. |
| :material/filter_alt: → **With any of these tags** | Keep only trials with any of these tags. |
| :material/filter_alt: → **Excluding tags** | Hide trials with any of these tags, such as *To exclude*. |
| :material/filter_alt: → **✕ Clear all filters** | Reset every filter in the panel. |
| **Filtered:** line under the trial picker | Check which filters are active and how many trials remain. In Full, a dot also appears on :material/filter_alt:. Choose **Clear filters** in either mode to restore the full list. |
| :material/edit: → **Show the trial summary above the plot** | Show or hide the row of facts about the trial above the plot. The pencil stays in place while it is hidden. |
| :material/edit: → field lists | Drag fields between *Shown* and *Available* to choose the trial summary's fields, and drag within *Shown* to reorder them. *Available* holds every field with one value per trial: participant, text and condition columns, the columns of any metadata table you attached, and statistics such as reading time and fixation count. A Share link keeps the *Shown* list by the app's field names (`trial_summary_fields=participant_id,@fixation_count`; `trial_summary_fields_json=[]` for none). |
| :material/edit: → **Field colors** | Give a field a highlight color. Its **✕** puts it back to the default gray. |
| :material/edit: → :material/refresh: **Refresh fields** | Check again which fields have one value per trial. |
| **Screen** and its **◀ ▶** | On a trial recorded over several screens: the screen to show. |
| :material/left_panel_open: **Data panel**, at the figure's top-left corner | Open a panel left of the plot with the trial's **Fixations** (onset, duration, position, word) or **AOIs** (each word box: ID, word, line, rectangle). Click a row to ring its fixation or word box in the figure; click a fixation or word box in the figure to select its row and scroll to it. **⌘+click** (Mac) or **Ctrl+click** (Windows, Linux) adds a fixation or word box to the selection, or takes it out again. The figure toolbar's **Box select** and **Lasso select** pick every fixation or word box inside the shape you draw. Both open the panel if it is closed, and the line above the table sums up the selection: how many, total and mean duration, and the words they cover. The link works in the static figure, without Animate or Compare, and exported and copied figures, share links, code and settings files keep the marks unless you turn off **Include the selection** in **Export** or **Share**. In an export bundle, only the figure of the reading on screen has them. The selection stays when you switch tables or close the panel, and clears when you open another trial or screen. **Style the selection** (:material/format_paint:) opens the menu that sets the marks' shape and color. **Annotate** below the summary flags or tags the picked rows; so does right-clicking a fixation or word in the figure. Annotated ones get a dashed outline on screen (orange when flagged, blue when only tagged) and **⚑** and **Tags** columns in the table. A link carries it as `data_panel=Fixations` or `data_panel=AOIs`. |

## On the plot { #on-the-plot }

The zoom and full-screen buttons work on every view. They are at the plot's
corner, or at the end of the replay controls, which appear above the plot while
**Playback** is on.

| Control | What it does |
| --- | --- |
| **−** and **+** | Zoom out or in. The text, markers and lines grow together, so the figure stays true to scale. You can also pinch, or scroll with ++ctrl++ or ++cmd++ held down. |
| Drag, or scroll | Move around a zoomed plot. |
| **↻** | Reset the zoom. |
| **⛶** | Show the plot in full screen. Press ++esc++ to leave. |
| Plot toolbar, shown when you point at the plot | Save the figure as a PNG. On the static figure, **Box select** and **Lasso select** pick fixations or word boxes, as described under **Data panel** above. |
| **Play**, **Pause**, **Restart** | Play the replay, pause it, or go back to its start. |
| **‹ ›** | Pause and step to the previous or next fixation, or gaze sample. When both can be stepped through, choose **Fixations** or **Gaze samples** in the list beside the arrows. |
| **Replay time** slider | Drag to a moment in the reading. With the slider in focus, ++left++ and ++right++ step one frame. |
| **Sampled preview** | Draw fewer samples of a long gaze trail while it plays. See [Playback settings](#animate-play-the-reading-as-a-video). |

## Plot controls

Choose **Hide** beside **Plot controls** to give the plot more room. You can still move between trials and screens. Choose **Show** in the same spot to bring the controls back. The exported figure keeps its size.

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/plot-controls.webp" title="Open full size"><img src="../../../assets/screenshots/controls/plot-controls.webp" alt="The Plot controls column" loading="lazy"></a>


The column has four parts: **Presets**, **Palette**, **Modes** and **Customize**. The **Presets** and **Palette** tiles appear in both modes, and in Full, **My presets** sits below the preset tiles. Click :material/expand_less: beside any of the four labels to fold that part away, and the browser remembers it for your next visit. A folded **Presets**, **Palette** or **Modes** line still names the current choice. Under **Modes**, the switches turn on comparison and, in Full, **Playback**, and the arrow beside each switch opens its settings. Beside a tall figure, the column scrolls on its own.

- **Layers** lists what the plot can draw. Click a layer’s name to edit its settings. The switch on the right shows or hides it. **Filters & highlights** applies to the current reading.
- **Axes** chooses the X and Y fields and configures the coordinate grid.
- **Figure** holds framing, titles, hover fields and legends.

Use **Find a setting** in Full when you know what you want to change. Type a word such as *arrow*, *font* or *margin* and choose a result to open its controls. You can also browse **Layers**, **Axes** and **Figure**. Each menu shows the common adjustments first. Open a named section for finer changes.

If you switch to Essentials while comparing readings, the comparison switch stays available.

### :material/movie: Playback settings { #animate-play-the-reading-as-a-video }

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/animate.webp" title="Open full size"><img src="../../../assets/screenshots/controls/animate.webp" alt="Playback settings" loading="lazy"></a>

Choose the **Replay** tile to replay the scanpath, or turn on the **Playback** switch under **Modes** to replay whatever
layers are on. Use the play and pause buttons and the time slider above the plot. To return to the still figure, choose
your design's tile (**Scanpath**, **Custom**, …) or turn **Playback** off. While a saved preset replays, choose
**Replay** again to return to it.
On a multipart recording, **Screen time** starts at the first fixation on the
selected screen. **Screen duration** covers that screen. The elapsed-time axis
starts at the first fixation of the whole trial. Select a fixation in the data
panel to see both offsets and find the recorded timestamp in the row. A shorter
window starts its own clock. With raw gaze, the replay starts at the earlier
of the first sample and the first recorded fixation.

Use **Switch to a single static plot** in the data panel to highlight selected
rows. It stops playback and closes Compare.

**Fixations without start times.** A replay plays each fixation at its recorded
start time. When some or all are missing, the static figure stays, with a note
that says how many. Choose **Replay with estimated times** to
estimate them. The choice stays on until you turn off **Start times** →
**Estimate missing** in Playback settings.

When a reading has no start times, the estimate comes from the fixation
durations: fixations play back to back, or with the pause you set under
**Gap (ms)**. When only some are missing, the recorded ones stay in
place. A missing one between two recorded ones is placed by the durations, with
the time left over shared equally between the pauses. Start times that are
incomplete and out of order are not used. The replay labels each estimated
time, and a note under it says how they were estimated.

Estimated times are used only to play the replay. Your data does not change:
the data panel and exported tables leave a missing start time blank, and no
measure or chart uses an estimated one.

For a saccades-only replay, open **Full**, leave **Saccades** on, and turn
**Fixations** off. Each line appears when the reading reaches its next fixation.
Turn on **Raw gaze** to replay timestamped samples, either alongside fixations or on their own. The default shows the latest measured point. Use the arrows above the figure to inspect individual samples at their recorded times, including samples between frames. A timestamped row without a usable position is labelled **Tracking lost**, even when the whole selected window falls inside a blink. If the reading also has fixations, choose **Gaze samples** or **Fixations** beside the arrows. In a comparison, choose the reading whose samples you want to step through. When a reading has no fixation onsets, they play only once you allow estimated times, from the first sample. Their alignment with the samples is then approximate. A shortened fixation window shows only samples between the selected fixations’ first recorded onset and last recorded end. If those times are missing, the window shows fixations alone. **Heatmap** is available in static views. For playback and frame stepping from the
keyboard, see [Keyboard shortcuts](index.md#keyboard-shortcuts). Open **Playback settings** in Full for these controls. The menu is grouped as below, and a tick box shares its row with its amount. A setting that has no effect right now is grayed, such as an amount whose box is not ticked, or the **Raw gaze** group for a reading without raw gaze.

| Control | What it does |
| --- | --- |
| **Speed** | How fast the video plays, from ×0.25 to ×8: ×1 is the participant's recorded pace, ×2 twice as fast, ×0.5 half as fast. |
| **Autoplay** | Start playing the replay as soon as the plot is shown. Otherwise it starts when you click play. A computer set to reduce motion always waits for play. |
| Timing line, such as **Trial** 12.3 s · **Playback** 6.2 s | For information only: the trial's reading time, and how long the video runs at this speed. It says so when the time is estimated. |
| *Current gaze* | |
| **Spotlight** → **Shade the rest** | Shade the whole screen except a circle around the current gaze. The scanpath stays visible over the shade. The circle follows the raw gaze point while **Raw gaze** is shown, and closes during a blink or a tracking gap unless **Hold last point** is on. Otherwise it follows the current fixation. In a comparison each reading has its own circle. Hide Fixations and Saccades to see the spotlight alone. Link: `v=2&gaze_spotlight=1`; command line: `--gaze-spotlight`; Python: `gaze_spotlight=True`. |
| **Shade the rest** → its slider | How dark the rest of the screen gets: 0.65 by default, 0 leaves it as it is, 1 is black. Link: `v=2&spotlight_shade=0.8`; command line: `--spotlight-shade 0.8`; Python: `spotlight_shade=0.8`. |
| **Spotlight** → **Size** | The circle's width as a share of the screen's width: 0.15 by default. Link: `v=2&spotlight_size=0.25`; command line: `--spotlight-size 0.25`; Python: `spotlight_size=0.25`. |
| **Word** → **Highlight** | Highlight the assigned word in place until its fixation ends. The dot stays where the eye landed. Hide Fixations and Saccades to follow the words alone. The highlight clears in gaps and for unassigned fixations. It needs visible, unredacted word labels. In a comparison the word must match the displayed text and box. A brief fixation can fall between GIF or MP4 frames. Use HTML to follow each fixation or step through them. Use `v=2&tab=animation&highlight_current_word=1` in a link, `--animate --highlight-current-word` on the command line or `highlight_current_word=True` in Python. |
| **Fixation** → **Grow from size** | The current fixation starts small and reaches its full size when its duration has passed, so a long fixation visibly takes longer. Link: `v=2&grow_fixations=1`; command line: `--grow-fixations`; Python: `grow_fixations=True`. |
| **Grow from size** → its slider | How small a growing fixation starts, as a share of its full size: 0.15 (the default) starts at 15 %. Link: `v=2&grow_start=0.3`; command line: `--grow-start 0.3`; Python: `grow_start=0.3`. |
| *Earlier fixations* | |
| **Fade** → **Draw at opacity** | Draw the fixations before the current one, their numbers and the saccades faded, so the current fixation stands out. Link: `v=2&fade_fixations=1`; command line: `--fade-fixations`; Python: `fade_fixations=True`. |
| **Draw at opacity** → its slider | In **Earlier fixations**, tick **Draw at opacity** to fade earlier fixations, their numbers and the saccades. They keep 30% of their opacity by default (`0.3`). Set `0` to hide them or `1` to keep their full opacity. Link: `v=2&fade_opacity=0.5`; command line: `--fade-opacity 0.5`; Python: `fade_opacity=0.5`. |
| **Trail** → **Keep only the last** | Keep only the last few fixations before the current one, with their numbers and the saccades between them; older ones disappear as the reading moves on. It works with **Fade**, which then dims the ones kept. Link: `v=2&trail_fixations=1`; command line: `--trail-fixations`; Python: `trail_fixations=True`. |
| **Keep only the last** → its number | How many fixations before the current one stay drawn: 3 by default, 0 keeps only the current one. Link: `v=2&trail_length=5`; command line: `--trail-length 5`; Python: `trail_length=5`. |
| *Raw gaze* | |
| **Show** | **Current point** shows the latest position. **Trail** shows the samples from the past 250 ms by default. **Full history** keeps every position reached so far. |
| **Show** → **Trail (ms)** | Set the length of the **Trail** in recording time, from 1 to 60,000 ms. Its length is independent of speed and frame interval. |
| **Samples** → **Hold last point** | For **Current point**, the marker normally disappears at an invalid position or after three median sampling intervals without a new sample. Turn this on to keep the last position until the next measurement. |
| **Samples** → **Fade by age** | Trail and Full history initially keep the layer opacity. Turn on fading to draw older points more faintly. |
| *Timing* | |
| **Start times** → **Estimate missing** | Play fixations that have no recorded start time at an estimated one. Off by default. Link: `v=2&estimate_onsets=1`; command line: `--estimate-onsets`; Python: `estimate_onsets=True`. |
| **Start times** → **Gap (ms)** | With estimated times, for data without fixation start times: the pause between one fixation's end and the next one's start, 0 by default (back to back). Recorded start times never move, so it is off when they already place every fixation. Link: `v=2&fixation_gap_ms=30`; command line: `--fixation-gap-ms 30`; Python: `fixation_gap_ms=30`. |
| **Smoothness** | How smooth the video is: **Coarse**, **Standard** or **Fine**. More frames play more smoothly but take longer to build. **Coarse** draws a frame every 300 ms of reading, up to 120 frames, **Standard** every 100 ms, up to 360, and **Fine** every 40 ms, up to 900. Moving either slider below makes it **Custom**. |
| Frame count | Shows the number of frames in this replay and the reading time between them. |
| **Frame timing** → **Frame interval** | Reading time between frames, in ms. |
| **Frame timing** → **Frame limit** | The maximum number of frames in the replay. For long trials, frames are spaced farther apart to stay within this limit. |

For a trail or full history with more than 2,000 usable samples in one reading, **Sampled preview** appears above the plot. It draws up to 2,000 points from each reading’s visible history, spaced by sample order, including the first and last. Turn it off to see every point. HTML opens in exact mode, movie frames use every visible sample, and raw-data downloads include the original rows.

### :material/compare: Compare { #compare }

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/compare-menu.webp" title="Open full size"><img src="../../../assets/screenshots/controls/compare-menu.webp" alt="The Compare menu" loading="lazy"></a>

To compare specific readings, turn on **Compare trials** under **Modes**.
Choose B in the [trial control bar](#trial-control-bar) above the plot.
Use **Add scanpath C** and then **Add scanpath D** for more readings.
Open **Compare settings** beside the switch to change the layout and labels.

To find other participants who read this text, open **Comparisons** below
the plot. Set **Match field** to **Same text — other participants**.
This option requires a mapped Text ID.

| Control | What it does |
| --- | --- |
| **Layout** | **Overlay** both scanpaths, or give each a panel, **Side by side** or **Top & bottom**. In **Replay**, the comparison is an overlay. |
| **Overlay text** (**Replay text** during playback) | Whose text and word boxes an overlay draws: **Both**, **A** or **B**. During playback, **Both** uses A’s. When screens, words or positions differ, the figure warns you. Choose **Stop playback and show side by side** to see each reading on its own stimulus. |
| **Reading labels** → **Label A** / **Label B** (and **C**, **D**) | Each reading’s name in the comparison legend and above its panel in a split view, written with fields such as `{participant_id}`. Empty uses the automatic label. |
| **Reading labels** → **Available fields** | The fields a label can use. |
| **Trial arrows** → **Step A and B together** | ◀ ▶ on either row move both scanpaths by one trial. |

### :material/palette: Presets, palette and saved presets { #design-presets-and-palette }

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/designs.webp" title="Open full size"><img src="../../../assets/screenshots/controls/designs.webp" alt="The preset tiles, palette and two saved presets" loading="lazy"></a>

Restyle the whole figure in one click, with a ready-made preset or one you
saved:

| Control | What it does |
| --- | --- |
| :material/timeline: **Scanpath** / :material/local_fire_department: **Heatmap** / :material/draw: **Illustration** | Ready-made presets: fixations and saccades over the text, a word-box heatmap, or a clean schematic. |
| :material/show_chart: **Gaze over time** | Plot horizontal fixation position (pixels) against time (seconds since the trial's first fixation onset). The line stays flat for each fixation's duration, then jumps to the next fixation. Each displayed reading needs recorded fixation onsets. Compare shows the two readings in separate panels, with time starting at each reading’s first fixation. |
| :material/build: **Custom** | Restore your last hand-edited figure, including its axes and palette. On another dataset, that dataset’s own screen stays, and so do its font, text size and colors where you changed none. Before you have edited any setting, or while Custom is already selected, it opens a dialog that points to **Customize** (**Show the settings**, or **Switch to Full** in Essentials) and, in Full with a hand-edited figure selected, offers **Save as a preset**. |
| :material/palette: **My presets** | Your saved presets. Click one to apply it. Its :material/more_horiz: menu (or a right-click) applies, updates, renames, duplicates, exports or deletes it. |
| :material/palette: **My presets** → :material/save: | Save the settings on screen as a named preset, to apply again later in one click. A preset includes the font and colors, but never the screen size, which stays the dataset’s own. |
| :material/palette: **My presets** → **Export** / **Import** | Download your presets as a file, or load a file of presets, to share a look with co-authors or move your presets to another computer. A preset in the file replaces yours of the same name. |
| **Palette** | Choose **Colorblind-safe**, **Grayscale** for print, or **High contrast**. The swatches preview each palette’s colors. You can still change the color of each layer in its own menu. For a grayscale comparison, A has filled markers and solid lines, and B has hollow markers and dashed lines. |

### :material/blur_on: Fixations

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/fixations.webp" title="Open full size"><img src="../../../assets/screenshots/controls/fixations.webp" alt="The Fixations menu" loading="lazy"></a>


Click **Fixations** to edit the markers. The switch shows or hides them.

| Control | What it does |
| --- | --- |
| **Color** | **One color** paints all fixations alike. A number such as duration uses a continuous scale. A category, such as a condition or a part of speech, keeps the same color in every trial of the dataset, even when filtering removes other categories. Up to 20 categories in the dataset get clearly different colors; with more, some colors are closer. The legend identifies missing values separately. |
| color box | With **One color**: the fixation marker color. With a number column: the color scale, with the same marks as in **Heatmap** → **Colors**. |
| **Color range and color bar** → **Range** | When markers are colored by a number: the values at the two ends of the color scale. **Auto** fits each trial. |
| **Marker appearance** → **Shape** | Choose the fixation marker shape: circle, square, diamond, triangle, cross, X, star, hexagon or heart. |
| **Size** | Set the marker size range: the smallest and largest marker diameter, in px. |
| **Size by duration** → **Scale** | Choose how duration sets marker size: square root (the default), linear, log, or relative to this figure (its shortest to its longest fixation). |
| **Size by duration** → **Durations** | Set the durations (ms) that get the smallest and the largest marker. Not used on the relative scale. |
| **Opacity** | Set the fixation marker opacity. Lower it to see overlapping fixations. |
| **Marker appearance** → **Outline** | Set the width (px) and color of the ring around each marker. A width of 0 draws none. |
| **Color range and color bar** → **Show** | Show the color scale's bar, when markers are colored by a number. |
| **Color range and color bar** → **Vertical** / **Horizontal**, **Angle**, **Size**, **Thickness**, **Length** | Set the bar's direction (right of the plot or below it), its tick-label angle and size, and its thickness and length. **Auto** sets the length for you. The heatmap and the raw gaze each have a color bar with settings of its own. |
| **Fixation index** → **Show** | Number each fixation in reading order. |
| **Fixation index** → color, **Size** | Choose the numbers' size in every view. For one scanpath, choose their color here. When comparing two scanpaths, each number uses its scanpath’s fixation color, including during replay. |
| **Marker appearance** → **Number position** | Put each number above its fixation, inside it, or below it. |
| **Position on the text** → **Snap** → **To line** | Move each fixation up or down onto its line of text. Downloads use the illustration. |
| **Position on the text** → **Position** | Choose where on its line a snapped fixation sits. |

### :material/arrow_outward: Saccades

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/saccades.webp" title="Open full size"><img src="../../../assets/screenshots/controls/saccades.webp" alt="The Saccades menu" loading="lazy"></a>


Click **Saccades** to edit the lines between fixations. The switch shows or hides the lines.

| Control | What it does |
| --- | --- |
| **Color** | Choose what decides the saccade color: **One color** for all; **Forward / regression**, two colors; or **By type**, a color per saccade type (forward, skip, refixation, return sweep, regression), with a legend. **Forward / regression** and **By type** need a word ID for each fixation, the word it landed on, mapped as the Fixations table's **Word ID** (such as EyeLink's `CURRENT_FIX_INTEREST_AREA_ID`). Without one, every saccade is drawn as *Off the text*. |
| color box | With **One color**: the saccade line color. |
| **Types** | With **Forward / regression** or **By type**: the color of each group, such as regressions or return sweeps. |
| **Line and arrow appearance** → **Style** | Choose the saccade line style: solid, dashed, dotted or dash-dot. |
| **Width** | Set the saccade line width (thickness), in px. |
| **Line and arrow appearance** → **Opacity** | Set the saccade line and arrow opacity. Lower it to bring the fixations forward. |
| **Source** | Shown when the fixations carry the tracker's recorded saccades (EyeLink Data Viewer's `NEXT_SAC_START_X` / `_Y`, `NEXT_SAC_END_X` / `_Y` columns). **Derived**, the default, draws each saccade from one fixation to the next. **Recorded** draws the tracker's own saccades, from their recorded start to their recorded end point, in the type of the fixation they leave; a reading without recorded saccades keeps the derived ones. Link: `saccade_source=Recorded`; command line: `--saccade-source recorded`; Python: `saccade_source="Recorded"`. |
| **Line and arrow appearance** → **Shape** | Choose the saccade shape. **Straight** draws lines. **Arc** draws arcs over the text, a schematic labeled *Illustration*. |
| **Direction arrows** → **Show** | Show saccade direction arrows: an arrowhead on each saccade, pointing where the eye went. |
| **Line and arrow appearance** → **Arrows** → **Position** | Place each direction arrow at the **Middle** of its saccade, the default, or at its **End**, touching the fixation the saccade lands on. Link: `saccade_arrow_position=End`; command line: `--saccade-arrow-position end`; Python: `saccade_arrow_position="End"`. |
| **Line and arrow appearance** → **Arrows** → **Size** | Set the saccade arrowhead size. |

### :material/article: Stimulus

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/stimulus.webp" title="Open full size"><img src="../../../assets/screenshots/controls/stimulus.webp" alt="The Stimulus menu" loading="lazy"></a>


The **Stimulus** switch draws the text and the stimulus image. The text rows, color included, start from the dataset's
Recording setup. Click **Stimulus** to adjust the text or image for this figure.

| Control | What it does |
| --- | --- |
| **Text** → **Show** | Show the stimulus text, the words the participant read, at their place on the screen. |
| **Text** → **Redact** | Mask stimulus words and their text IDs. Other columns selected under **Figure → Hover fields** still travel with the HTML figure. Review those selections and the separate **Stimulus image** switch before sharing. |
| **Text appearance** → **Fit** → **Fit to word boxes** | Size the stimulus text from its word boxes, instead of a fixed font size. |
| **Text appearance** → **Fit** → **Spacing** | With **Fit to word boxes** on: the distance between lines, in font sizes. The font size is that distance divided by this value, so 3 leaves a blank line above and below. |
| **Text appearance** → **Size** | With **Fit to word boxes** on: the size of the axis and legend text, in px. Off: the stimulus text's size too, in px or pt. |
| **Text appearance** → **Font** | Choose the stimulus text font (typeface). *Other font…* takes any font name. |
| **Text appearance** → **Color** → text color | Choose the stimulus text color. |
| **Word highlights** → **Highlight words** | Highlight words in the stimulus text, such as the answer span. |
| **Word highlights** → word column | Choose which words to highlight: a true/false word column, such as the critical span. **Never fixated** (`total_skip_flag`) marks the words the reader never fixated. It is listed when the Words table has a fixation count or a total fixation duration. A first-pass skip column, such as `IA_SKIP`, also marks words the reader came back to later. **Flagged words** and **Tagged words** mark the ones you [annotated](#annotation-highlights); **Tags** keeps to some tags. |
| **Word highlights** → **Style** | **Mark text** changes the color of the selected words. **Mark border** outlines the span. Both have a color picker. **Underline** draws a line beneath each selected word in the current text color. A border can stay visible with text and ordinary word boxes hidden. Each split panel outlines its own stimulus. |
| **Word highlights** → **Select highlighted AOIs** | Open the AOI table with the words flagged by the selected column. To give a continuous span a name, choose **Mark as phrase** below the table. |
| **Word highlights** → **Selected** | How the words you pick in the figure or the data panel are marked: **Shade box**, **Mark text**, **Mark border** or **Underline**, and the color. |
| **Word highlights** → **Passage phrases** | Select a saved phrase to underline it, choose **No phrase** to hide it or use **Select in AOIs** to see its rows. You can also open the AOI table and select the words yourself. |
| **Stimulus image** → **Show** | Show the stimulus image, the screen as shown in the experiment, under the scanpath. |
| **Stimulus image** → **File** | Upload a stimulus image (PNG, JPEG, GIF or WebP) to draw under the scanpath. It replaces the image for the selected reader, trial and screen, including in export bundles. Other screens keep their own images. Choosing a new file replaces the previous upload. Share links omit the file. |
| **Stimulus image** → **Opacity** | Set the stimulus image opacity. Lower it so the scanpath reads over it. |
| **Stimulus image** → **Offset** → **X** / **Y** | Move (nudge) the stimulus image left, right, up or down, in px, to line it up with the word boxes. |
| **Stimulus image** → **Scale** | Resize (scale) the stimulus image so its text matches the word boxes. |

### :material/crop_square: Word boxes

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/word-boxes.webp" title="Open full size"><img src="../../../assets/screenshots/controls/word-boxes.webp" alt="The Word boxes menu" loading="lazy"></a>


The **Word boxes** switch draws each word’s interest area. Click **Word boxes** to set its outline and fill.

| Control | What it does |
| --- | --- |
| **Outline** color | Choose the word box outline (border) color. |
| **Outline** opacity | Set the word box outline opacity. 0 hides the outlines. |
| **Fill** color | Choose the word box fill color, inside each box. |
| **Fill** opacity | Set the word box fill opacity. 0 draws outlines only. |

### :material/local_fire_department: Heatmap

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/heatmap.webp" title="Open full size"><img src="../../../assets/screenshots/controls/heatmap.webp" alt="The Heatmap menu" loading="lazy"></a>


The **Heatmap** switch shows where reading concentrated. Click **Heatmap** to choose the measure, colors and scale.

| Control | What it does |
| --- | --- |
| **Draw as** | Choose the heatmap style: **Word boxes** colors each word box, **Smoothed** blurs the fixations with a Gaussian. Compare always uses word boxes. |
| **Smoothing and scale** → **Blur** | For **Smoothed**: how far each fixation spreads, in px. **Auto** picks it from the size of the data. |
| **Measure** | Choose what the heatmap measures: total fixation duration (dwell time), or **Fixation count**. |
| **Colors** | Choose the heatmap colors (color scale). Most scales go steadily from light to dark or back, which suits amounts such as reading time. The menu marks those that don't: **Turbo** and **Spectral** (rainbow) and **RdBu** (two-sided). |
| **Smoothing and scale** → **Scale** | Choose a linear or log heatmap scale. |
| **Smoothing and scale** → **Range** | The values at the two ends of the color scale: dwell time (ms) or fixation count. **Auto** runs from 0 to the trial’s highest value. Set the range, or choose **Use this heatmap range for other trials** under the plot, to compare trials on one scale. With **Smoothed**, one fixation counts in full where it landed and fades with distance, and nearby fixations add up. |
| **Opacity** | Set the heatmap opacity. **Auto** uses 0.5 for word boxes and 0.45 for smoothed. |
| **Color bar** → **Show**, orientation, **Angle**, **Size**, **Thickness**, **Length** | Show the heatmap color bar, and set its orientation, label angle and size, thickness and length. |

### :material/grain: Raw gaze

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/raw-gaze.webp" title="Open full size"><img src="../../../assets/screenshots/controls/raw-gaze.webp" alt="The Raw gaze menu" loading="lazy"></a>


The **Raw gaze** switch draws the recorded gaze samples. Click **Raw gaze** to set their appearance.

| Control | What it does |
| --- | --- |
| **Sample color** | **By time** (the default) colors one reading’s samples by recorded time, or by sample order when timestamps are missing. **One color** draws every sample in the color you pick, which samples with neither timestamps nor an order always use. In Compare, each reading has its own color. |
| **Dot size** | Set the raw gaze sample marker size. |
| **Opacity** | Set the raw gaze sample opacity. |
| **Color bar** → **Show**, orientation, **Angle**, **Size**, **Thickness**, **Length** | With **By time**: show the color bar, in seconds since the reading’s first sample, or in sample order when timestamps are missing. Set its orientation, label angle and size, thickness and length. A chart whose axis is already the time draws none. |
| **Legend** → **Show** | Name the samples in the plot's legend. Off by default. In playback the entry stays through blinks and tracking loss. |

To inspect samples from one reading, open **Axes → Axis layout**. Choose the horizontal or vertical gaze position, the word number, or a recorded pupil measurement. The [table of layouts](#axis-layouts) lists them. These presets turn on **Raw gaze**.

In the sample data, the clock starts at trial onset and each screen's samples start when the reader sees that screen. A sample with missing gaze coordinates has no pupil area either, so the pupil chart shows a gap there. The raw table and its exports keep those samples.

### :material/filter_list: Filters & highlights

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/filters.webp" title="Open full size"><img src="../../../assets/screenshots/controls/filters.webp" alt="The Filters & highlights menu" loading="lazy"></a>


**Filters & highlights** changes the plot and replay. **Active** means a fixation range, filter or highlight applies to at least one reading. To narrow the list of whole trials, open :material/filter_alt: beside **Select trial**.

| Control | What it does |
| --- | --- |
| **Fixations** → **Index range** | Show only some fixations: a range of the reading order, such as fixations 10 to 40. |
| **Keep this range across trials** | Keep that fixation range when you move to another trial. Off, it applies to this trial only, and the next trial shows all its fixations. |
| **Short** / **Long** | Find fixations shorter or longer than the cutoff (80 ms and 800 ms by default). **Show** keeps the usual marker and **Highlight** changes its appearance. **Hide** removes the marker and skips the fixation in replay and fixation-index sequences. Replay lines connect the remaining fixations. Spatial saccade lines and heatmaps on static plots still use the hidden fixation. |
| **Outside the text** | Highlight or hide fixations that land in no word box. |
| **Near a blink** | Highlight or hide fixations at or next to a blink. Needs a column that marks the blink rows, `blink_before` / `blink_after` flags (this fixation comes right before / right after a blink), or `CURRENT_FIX_BLINK_AROUND` from a Data Viewer fixation report. See the [recognized names](../loading-data/column-names.md#extra-fixation-columns). |
| **Flagged** / **Tagged** | Highlight or hide the fixations you flagged or tagged. **Tagged** takes every tag, or only the ones you choose. See [Highlight what you flagged or tagged](#annotation-highlights). |
| **Highlight markers** → shape and color | Choose the marker shape and color of each highlighted fixation kind, and of the **Selected** fixations. An open shape goes around the fixation; a cross or star sits on it. |
| **Saccades** → **Types** | Show only some saccade types, such as regressions or return sweeps. Empty draws all. Needs a word ID for each fixation, as for coloring saccades by type. |

#### Highlight what you flagged or tagged { #annotation-highlights }

A flag or tag puts a dashed outline on the fixation or word, on screen only. To
have it in your exports too, with a shape and color you choose:

1. Right-click a fixation or word and choose **Flagged for review** or **Add tags…**. To annotate several at once, select them and choose **Annotate**.
2. For fixations, set **Flagged** or **Tagged** to **Highlight** in **Filters & highlights**. For words, choose **Flagged words** or **Tagged words** under **Stimulus** → **Word highlights** → **Highlight words**.

The highlight applies to every trial, the replay, Compare and export bundles. In Compare, a scanpath from
another dataset shows none. A Share link carries these settings but not the
annotations, so the person who opens it sees their own. Send them the file from
**Data Management** → **Annotations** → **Export**.

=== "Python"

    ```python
    words, fixations = sps.add_annotations(words, fixations, "annotations.json")
    fig = sps.plot_scanpath(
        words,
        fixations,
        fixation_flags={
            "flagged": {"mode": "Highlight"},
            "tagged": {"mode": "Highlight", "tags": ["Review"]},
        },
        highlight_column="annotation_tags",
        highlight_tags=["Review"],
    )
    ```

=== "CLI"

    ```bash
    scanpath-studio render --words words.csv --fixations fixations.csv \
        --annotations annotations.json \
        --fixation-flags flagged=highlight \
        --fixation-flags "tagged=highlight,tags=Review" \
        --highlight-column annotation_tags --highlight-tags Review \
        -o scanpath.png
    ```

### Axes

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/plot-axes.webp" title="Open full size"><img src="../../../assets/screenshots/controls/plot-axes.webp" alt="Axes tab with chart presets and custom axis fields" loading="lazy"></a>

Choose a chart preset, or set the X and Y fields individually. Open **Coordinate grid** to style the screen grid.

| Control | What it does |
| --- | --- |
| **Axis layout** | Choose what the two axes show: the screen, or a chart from [this list](#axis-layouts). |
| **Reverse horizontal axis** / **Reverse vertical axis** | Run a chart axis the other way, for example to put the first fixation at the top. The screen view keeps the stimulus as shown. |
| **Layers** → **Connect fixations in order** | The name of the **Saccades** layer while the axes show a chart. It joins each reading’s fixations in reading order, also with the fixation markers hidden. **Hide** filters also apply to the line. On a position-over-time chart the line is a staircase, flat for each fixation’s duration, and each bar spans that duration. |
| **Choose axis fields** → horizontal / vertical | Choose fixation fields or raw gaze measurements. For samples, try pupil size or gaze position against recorded time or sample number. Each layer draws the fields it contains. Screen Y increases downward. **Screen X and Y** restores the stimulus view. Static comparisons overlay both readings on one pair of axes, or use shared ranges in side-by-side or stacked panels. Each reading keeps its own elapsed-time origin. A replay uses screen coordinates. |
| **Titles and ticks** | The **axis and legend text color**, on every view: a chart's axis titles and tick labels, legends and color bars (link `font_color=%23111111`, command line `--font-color '#111111'`, Python `font_color="#111111"`). On a chart: show or hide each axis title, or write your own (blank keeps the field's name); put the vertical title **Above the plot**, as one line over the tick labels, for a short chart; set the **tick step** in the axis's units (blank: automatic) and a **tick suffix** such as ` s`; and fix each axis's **range** in its units (**Auto** fits what is drawn). Link: `x_axis_title=Time&show_y_axis_title=1&y_axis_title_position=above&x_tick_step=1&x_tick_suffix=%20s&chart_x_range=0,3`; command line: `--x-axis-title Time --y-axis-title-position above --x-tick-step 1 --x-tick-suffix ' s' --chart-x-range 0 3` (`--y-axis-title ''` hides a title); Python: `x_axis_title="Time", y_axis_title_position="above", x_tick_step=1, x_tick_suffix=" s", chart_x_range=(0, 3)`. |
| **Coordinate grid** → **Show coordinate grid** | Show a grid of screen coordinates, in px. |
| **Coordinate grid** → **Grid spacing and labels** | Set the **Distance between grid lines (px)**, or tick **Set spacing automatically**. |
| **Coordinate grid** → **Grid spacing and labels** → **Grid label size (px)** | Set the grid label (tick label) font size. |

#### Axis layouts { #axis-layouts }

| Axis layout | What it charts |
| --- | --- |
| **Screen X and Y** | The reading on its stimulus, the default. |
| **Horizontal position over time**, **Vertical position over time** | Where on the screen each fixation is, against the time since the trial's first fixation. |
| **Word number over time** | Which word each fixation is on, against the same time. |
| **Horizontal position by fixation index**, **Vertical position by fixation index** | Where on the screen each fixation is, in reading order. |
| **Duration by fixation index**, **Elapsed time by fixation index** | How long each fixation lasts, or when it starts, in reading order. |
| **Fixation index by word number** | When in the reading each word is fixated. |
| **Horizontal gaze position**, **Vertical gaze position**, **Word number**, **Pupil area** or **Pupil diameter** *over recorded time* | The gaze samples, for the measurements your Raw gaze table has. Samples without timestamps are charted *by sample number*. |

The fixation charts over time, and **Elapsed time by fixation index**, need
recorded fixation start times. Their zero is the trial’s first recorded onset,
also when you view a later screen or a narrower fixation window. The gaze sample
charts use the samples' own timestamps.

On a chart with word numbers, each gaze sample is drawn on the word whose box it
falls in, and so is each fixation when the data has no Word ID column. Samples
and fixations outside every word box, and fixations whose Word ID is blank, are
not drawn.

![Vertical screen position by elapsed time for a sample-data reading](../../assets/screenshots/elapsed-reading-chart.jpg)

Each dot is a fixation. The clusters step down as the reader looks lower on the screen. Around 39 seconds, the reader looks back near the top.

### Figure { #figure-canvas }

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/figure-canvas.webp" title="Open full size"><img src="../../../assets/screenshots/controls/figure-canvas.webp" alt="The Figure tab and its four settings menus" loading="lazy"></a>

Open **Screen & framing**, **Title & labels**, **Hover fields**, or **Legends**.

| Control | What it does |
| --- | --- |
| **Screen & framing** → **Plot background**, **Background color** | Choose the figure background: white, light gray, gray, black or a color of your own. |
| **Crop to data** | Crop (zoom) the figure to the part of the screen with data, instead of the whole screen. |
| **Margins and border color** → **Crop margin (px)** | Set the crop margin: the space around the data when cropping. **Set crop margin automatically** uses 5% of the data's width and height, at least 20 px. |
| **Axis range** → **X**, **Y** | Set the part of the screen each axis shows, in screen pixels, instead of the whole screen or the crop: X from left to right, Y from top to bottom. Untick **Auto** and drag the range or type its ends, which may lie past the screen. **Auto** puts the axis back to following **Crop to data**. The same range applies to every trial, the replay and Compare; reading charts ignore it. Link: `x_range=100,900&y_range=50,400`; command line: `--x-range 100 900 --y-range 50 400`; Python: `x_range=(100, 900), y_range=(50, 400)`. |
| **Show plot border**, **Margins and border color** → **Border color** | Show a 1 px border around the plot area, and choose its color. It marks the edge of the screen, or, with **Crop to data**, the edge of the cropped area. |
| **Illustration label** → **When to show the label** | Choose when the figure carries an *Illustration* note, saying it does not show the recorded positions. **Automatically** adds it when a setting changes the geometry or the data (such as snapping fixations to a line or drawing saccades as arcs), **Always** adds it to every figure, and **Never** leaves it out. |
| **Illustration label** → **Label text** | Write the *Illustration* label's text. Empty writes "Illustration ·" followed by the reasons. |
| **Show title**, title text and **Text size and color** | Add a figure title above the plot, and set its font size. `{field}` inserts a value of the trial. |
| **Show caption**, caption text and **Text size and color** | Add a figure caption below the plot, and set its font size and color. `{field}` works here too. |
| **Add “Made with Scanpath Studio” below the plot** | Add a small *Made with Scanpath Studio* line under the plot. |
| **Hover fields** → **Fields on a word** / **Fields on a fixation** | Choose the hover fields: what the tooltip shows when the mouse is over a word or a fixation. |
| **Legends** → **Show on the figure** | Show or hide each legend the figure draws: **Compare (A/B)**, **Saccade types**, **Fixation colors**, **Fixation sizes** or **Text highlight**. The fixation size legend starts hidden. Select **Fixation sizes** to include it in a saved figure. |
| **Legend position and style** → position | Choose the position of each legend: a corner, the middle of an edge, or down a side, outside or inside the plot. |
| **Legend position and style** → arrangement | Choose the arrangement of each legend: **Auto**, **Stacked** or **Side by side**. |
| **Legend position and style** → text size | Set the legend text (font) size, in px. Empty uses the figure's text size. |

### :material/restart_alt: Reset

<a class="sps-ctl sps-ctl--menu" href="../../../assets/screenshots/controls/reset.webp" title="Open full size"><img src="../../../assets/screenshots/controls/reset.webp" alt="Undo and Redo arrows beside Reset" loading="lazy"></a>

At the foot of the plot controls, in **Essentials** and **Full**, use the arrows beside **Reset** (or ++ctrl+z++ / ++cmd+z++ and ++shift+ctrl+z++ / ++shift+cmd+z++) to step through your last 30 plot changes. Presets and a confirmed reset each count as one change.

| Control | What it does |
| --- | --- |
| **Undo** | Restore the previous plot settings for the current dataset. Switching trials keeps you on the newly selected trial. |
| **Redo** | Reapply the change you undid. Making a new plot edit clears the redo list. |
| **Reset** | After you confirm, reset every plot setting to its default, **Filters & highlights** included. Annotations, trial filters, data and the selected trial stay. |

Changing datasets starts a fresh history. A trial-specific fixation window drops out of history when you leave that reading.

## In Compare

<a class="sps-ctl sps-ctl--wide" href="../../../assets/screenshots/controls/compare-row.webp" title="Open full size"><img src="../../../assets/screenshots/controls/compare-row.webp" alt="The trial control bar in Compare: scanpath A's row, and B's under it" loading="lazy"></a>

With **Compare** on, scanpath B gets a second row in the trial control bar, and
several menus split into a group for each scanpath: **Scanpath A**, **Scanpath B**, and **C** and **D** when you add them.

| Control | What it does |
| --- | --- |
| **Dataset B** | Choose the dataset scanpath B comes from. A public dataset is listed once its files are on this computer, as in **Select dataset**. To reopen a shared comparison with a public dataset, the recipient needs the corpus on their computer. If the link opens only A, open the named corpus as the main dataset to locate or download its files, then reopen the link. |
| **Trial B**, slider, **◀ ▶** | Choose scanpath B's trial: 📄 marks the same text, 👤 the same participant. |
| **Screen B** | On a trial recorded over several screens: B's screen to show. |
| **✕** on B's row | Remove scanpath B. C takes B's place with its reading and settings, and D takes C's; with B alone, Compare turns off. |
| **Add scanpath C**, then **D** | Compare up to four scanpaths. Each added row is laid out as B's: its own dataset, trial, slider, **◀ ▶**, screen, **⇅** and :material/filter_alt:; **✕** removes it. C and D take the palette's third and fourth colors. A Share link and a settings file keep their readings. |
| **⇅** on B's, C's or D's row | Sort that scanpath's trial list, apart from the others. The default, **Same text, then same participant**, lists trials of A's text first, then A's participant, then the rest. You can also sort by any field, as on A's row. |
| :material/filter_alt: on B's, C's or D's row | Filter that scanpath's trials, apart from the others. |
| **Layers** → **Fixations** → **Scanpath A** to **D** → **Color**, **Size**, **Opacity** | Choose each scanpath's fixation marker color, size range and opacity. When the markers are colored by a column, **Color** becomes **Outline**. |
| **Layers** → **Saccades** → **Scanpath A** to **D** → **Color**, **Style**, **Width** | Choose each scanpath's saccade line color, style and width. |
| **Layers** → **Word boxes** → **Scanpath A** to **D** → **Line**, **Fill** | Choose each scanpath's word box outline and fill colors and opacities. |
| **Layers** → **Heatmap** → **Scanpath A** to **D** → **Colors** | Choose each scanpath's heatmap colors (color scale). |
| **Layers** → **Raw gaze** → **Scanpath A** to **D** → **Color** | Choose each scanpath's raw gaze sample color. |
| **Layers** → **Filters & highlights** → **Reading A** to **Reading D** | Set each scanpath's fixation range, its fixation rules (show, highlight or hide) and its saccade types. The shape and color of the highlight markers are the same for all of them. |

## Under the plot

<a class="sps-ctl sps-ctl--wide" href="../../../assets/screenshots/controls/under-the-plot.webp" title="Open full size"><img src="../../../assets/screenshots/controls/under-the-plot.webp" alt="The tabs under the plot" loading="lazy"></a>

In **Essentials**, use **Export** for the current figure or replay and
**Share** to reopen or reproduce the view. Switch to **Full** for
**Annotations**, **Stimulus & context**, **Comparisons** and **Export bundle**.

| Tab | Control | What it does |
| --- | --- | --- |
| :material/edit_note: **Annotations** | :material/star: **Star** | Choose **Whole trial** or **This screen**, then star it. The trial filter uses whole-trial stars. **Open** in the dataset’s annotations returns to the exact saved screen. |
| | **Tags** / **Add a tag** | Select an existing tag or add one, such as `exclude`. On a trial with several screens, choose **Whole trial** if you want to keep or hide the trial by tag using :material/filter_alt:. |
| | **Notes** | Write a free-text note on the trial. |
| :material/article: **Stimulus & context** | :material/settings: **Fields** → **Context fields** | Choose the trial context to show, such as the text's title, a question or an answer. |
| | :material/settings: **Fields** → **Highlighted spans** | Choose true/false word columns to highlight in the text, each with a summary line. |
| | **Mark a phrase** | In Full, choose the first and last words and name the phrase. You can also select consecutive rows in the **AOIs** table and choose **Mark as phrase**. The underline follows the same words on the same screen across readers. It appears in this panel and on single static plots with visible words. Marks stay in this session and are omitted from links and exports. |
| :material/difference: **Comparisons** | **Match field** | Compare with other trials: show the trials that share this trial's value of a field, such as the same text (offered when the dataset maps a Text ID). A Share link copied after opening this tab reopens it on the same field (`match=same_text`, `match=same_participant` or a column name). The panels use the plot's axes; on a reading chart they share one horizontal range. |
| | **View** | **Grid** draws each match in its own panel. **Overlay** draws the selected trial and the page's matches on one figure, each in its own colour, named in the legend and in the chip table, the selected one marked *(selected)*. A Share link copied from Comparisons keeps it (`match_view=overlay`). When the words or screen layout differ, the grid keeps the readings separate. A word-number axis also needs corresponding words. |
| | **Columns** | Set how many comparison panels per row, from 1 to 4. A Share link copied from Comparisons keeps it (`match_columns=3`). |
| | **Show selected trial** | Draw the selected trial as the grid's first panel, marked *(selected)* as in the table above it. Off by default. The overlay always draws it. A Share link copied from Comparisons keeps it (`match_selected=1`). |
| :material/file_export: **Export** | **Download format** | For a still figure, choose PNG, SVG, PDF, TIFF or interactive HTML. For a replay, choose HTML with playback controls or render a GIF or MP4 clip. |
| | **Width**, unit, **DPI** | Set the print width (mm or in) and resolution (DPI) for PNG or TIFF. A blank width writes the figure at three times its screen size. |
| | **Trials to include** | Choose which trials to export in the bundle: **This trial**, **All filtered trials**, **All trials of one participant**, **All trials of one text**, or **All trials, ignoring filters**. |
| | **Formats** / **Tabular data** / **Table format** | Choose the bundle's figure formats, the data tables to include, and their format (CSV, Parquet or both). |
| | **Replay videos**, **Resolution**, **Frame cap** | Add a video of each trial's replay to the bundle, as MP4, GIF or both, and set its size and the most frames each video draws. The videos follow [Playback settings](#animate-play-the-reading-as-a-video). |
| | **Layers as separate files** | Export each visual layer (fixations, saccades, word boxes…) as a separate file, to stack in a vector editor. |
| | **Annotations (JSON)** / **Settings file (JSON)** | **Settings file**: beside each trial's figure, a `plot_config.json` recording how it was drawn (layers, colors, sizes, screen, title and caption), so the figures are documented. **Annotations**: one `annotations.json` with the annotations on the exported trials, fixations and words, which :material/database: **Data Management** → **Current dataset → Annotations** can import again. |
| | **File path pattern** | Set the file names inside the export bundle. |
| | **Build export** | Build the export bundle (a zip) to download. |
| :material/share: **Share** | **Link** | Copy a link that reopens this trial and its settings. The link names only the settings you changed and the version of the defaults behind the rest, so it opens the same figure after an update changes a default. **Show full link** wraps a long link so you can read all of it. The sample data works anywhere. A public dataset has to be downloaded on the recipient's side. For each dataset you imported, send its data files and setup file (**Current dataset** → :material/edit: **Edit dataset** → **Download setup file**) so they can add it under the same name. If they have A but still need B for a comparison, the link opens A and names the dataset to add. On your own computer the link still works after either dataset is renamed. A `localhost` link opens where the app runs at the same address. |
| | **Code** → **Python** / **CLI**, **Show every option** | Get the Python or command-line code that redraws this figure, for scripts and reproduction. |
| | **Settings file** → **Download settings** / **Restore settings** | Check **Settings preview** and choose **Download settings** to save a copy. To use it again, open the matching dataset and load the file with **Restore settings**. |
