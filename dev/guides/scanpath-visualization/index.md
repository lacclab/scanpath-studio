# Scanpath visualization

1. Views and Help.
1. The **Essentials | Full** switch ([below](#essentials-and-full)).
1. The trial control bar: dataset, trial, screen, sort (⇅) and filter ().
1. The trial's summary.
1. The figure.
1. Plot controls.
1. The tabs: Annotations, Stimulus & context, Comparisons, Export and Share.

The **Scanpath View** draws one reading at a time, at the size of the screen it was recorded on.

Looking for a specific button?

[All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md) lists every button and setting on this view, menu by menu, with a picture of each menu. Search it for what you want to change, such as *saccade color* or *legend position*.

## Essentials and Full

The Scanpath View opens in **Essentials**, with the main controls for exploring a reading. Switch to **Full** in the top bar whenever you want more options. The app remembers your choice in this browser.

Essentials shows:

- the dataset and trial pickers with **◀ ▶**;
- the plot, which starts with a replay on a new visit;
- the **Animation** tile, five static views and the **Palette** tiles;
- **Undo**, **Redo** and **Reset** at the foot of the plot controls;
- the **Export** tab, for the figure on screen, and **Share**.

The **More** buttons show which additional controls are available in Full and offer **Switch to Full**. Both modes keep the selected view and palette. An active comparison keeps its switch in Essentials. Settings you chose in Full, such as trial filters, remain active in Essentials; a short note tells you when they apply. Starting a tutorial from **Help** switches to Full for the current visit. **Corpus Analysis** and **Data Management** are the same in both modes.

To open a mode for one visit, add `?ui=full` or `?ui=essentials` to the app's address (use `&` if the address already has a `?`). This leaves your saved choice unchanged. Links created with **Share** use the recipient's own mode.

The numbered regions above and the rest of this guide describe Full.

## Choose a trial

Pick a trial in **Select trial** above the plot, or step through the list with **◀ ▶**. The filter () beside it narrows the list by text, participant, condition or annotation, and **⇅** sorts it. On a trial recorded over several screens, **Screen** picks the screen to draw. When several participants have the same trial ID, the list shows each reading with its participant in brackets, such as `3 [p2]`.

[All controls → Trial control bar](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/#trial-control-bar) describes each control.

### Keyboard shortcuts

| With focus on                                    | Keys                                                  | Action                                                    |
| ------------------------------------------------ | ----------------------------------------------------- | --------------------------------------------------------- |
| The page, plot background or trial arrow buttons | `Left` / `Right`                                      | Previous or next trial in the current list (A in Compare) |
| The page, plot background or trial arrow buttons | `Shift`+`Left` / `Shift`+`Right`                      | Previous or next trial for B in Compare                   |
| The page or plot background                      | `Space`                                               | Play or pause the replay                                  |
| Anything but a text field                        | `Ctrl`+`Z` / `Cmd`+`Z`                                | Undo the last plot change                                 |
| Anything but a text field                        | `Shift`+`Ctrl`+`Z` / `Shift`+`Cmd`+`Z`, or `Ctrl`+`Y` | Redo it                                                   |
| The **Replay time** slider                       | `Left` / `Right`                                      | Pause and step one frame                                  |
| The **Replay time** slider                       | `Home` / `End`                                        | Jump to the first or last frame                           |
| The **Replay time** slider                       | `Space`                                               | Play or pause from the current frame                      |

**Help → Keyboard shortcuts** lists them in the app. With **Step A and B together** on, either pair of trial shortcuts steps both readings. Use `Tab` and `Shift`+`Tab` to reach the replay controls. The slider keys also work in downloaded HTML replays.

## Control the layers

Both modes start with the same **Presets** tiles and **Palette**. In Full, use **Find a setting** to jump to a control by name, or open **Layers** to change what appears in the plot. Click a layer’s name to edit its settings or its switch to show or hide it. Choose **Axes** to chart the reading by fixation order or time. **Figure** holds the settings for the whole plot, including framing, titles and legends.

Inspect a scanpath here

Hover over a fixation to read its details. Use **+** to zoom in, then drag to move around the passage. Choose **↻** to reset the zoom.

**Gaze over time** plots elapsed seconds along the horizontal axis and horizontal screen position in pixels on the vertical axis. The line steps through the reading: it stays flat for as long as each fixation lasts, then jumps to the next fixation, so a forward saccade is a rise and a regression or return sweep a drop. To chart word numbers instead of pixels, open **Axes** and set **Axis layout** to **Word number over time**. With **Raw gaze** on, each gaze sample is drawn on the word whose box it falls in, and so is each fixation your data gives no Word ID. Those outside every word box are not drawn, and a note under the figure counts them. Choose **Animation** to replay the reading on the text, and **Gaze over time** to come back to the chart. **Custom** brings back your last hand-edited figure.

| Section                  | What it controls                                                                                                      |
| ------------------------ | --------------------------------------------------------------------------------------------------------------------- |
| **Presets**              | choose one: **Animation** (the replay), **Scanpath**, **Heatmap**, **Illustration**, **Gaze over time** or **Custom** |
| **My presets**           | save a named preset, apply it to another reading, or share it                                                         |
| **Palette**              | choose **Colorblind-safe**, **Grayscale**, or **High contrast**                                                       |
| **Compare trials**       | add a second reading over this one, beside it, or below it                                                            |
| **Playback settings**    | set playback speed, autoplay, and frame quality                                                                       |
| **Fixations**            | the fixation markers: color, shape and size, and the fixation index                                                   |
| **Saccades**             | the saccade lines and arrows, in one color, by direction or by saccade type                                           |
| **Stimulus**             | the text (or redacted blocks), highlighted words, the stimulus image, the font and the background                     |
| **Word boxes**           | each word's box: outline and fill, color and opacity                                                                  |
| **Heatmap**              | where fixations concentrate, by fixation count or duration                                                            |
| **Raw gaze**             | the gaze samples as recorded                                                                                          |
| **Filters & highlights** | which fixations and saccades are drawn, and which stand out                                                           |
| **Axes**                 | chart presets, X and Y fields, and the coordinate grid                                                                |
| **Figure**               | screen framing, title and labels, hover fields and legends                                                            |

[All controls → Plot controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/#plot-controls) describes every setting in each menu.

The default settings follow common recommendations for scientific figures: colors that readers with color blindness can tell apart, color scales that go steadily between light and dark, and the same size and color scales for all scanpaths in a figure ([Wilke, 2019](https://clauswilke.com/dataviz/); [Crameri et al., 2020](https://doi.org/10.1038/s41467-020-19160-7)). They are a starting point that you can adapt to your needs.

\[!\[

\](../../assets/workflows/plot-controls_poster.webp)\](../../assets/workflows/plot-controls.mp4)

## Under the plot

| Tab                    | What it is for                                                                                                                                                                                                               |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Annotations**        | Star, tag and write notes on the trial, to find or filter it later.                                                                                                                                                          |
| **Stimulus & context** | The trial's context, such as its title, question and answers, and its highlighted word spans.                                                                                                                                |
| **Comparisons**        | Show the other trials that share a field with this one, such as other readings of the same text, in a grid of small figures.                                                                                                 |
| **Export**             | Download the figure on screen (PNG, SVG, PDF, TIFF or HTML) or its replay (HTML, GIF or MP4), or build a zip bundle of figures and data for many trials.                                                                     |
| **Share**              | **Link** reopens this trial with these settings for anyone who has the same dataset. **Code** gives the Python or CLI code that redraws the figure. **Settings file** shows the plot settings, saves them and restores them. |

[All controls → Under the plot](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/#under-the-plot) lists each tab's controls.

Watch the tabs under the figure

\[!\[

\](../../assets/workflows/subtabs_poster.webp)\](../../assets/workflows/subtabs.mp4)

## Render in code

Set up a figure in the app, then open **Share** → **Code** for the Python or CLI code that redraws it. For a dataset you imported, replace the placeholder file paths with your own.

Python and CLI: render the sample data

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
fig = sps.plot_scanpath(
    words, fixations, "l37_273", "l37_273_2_1_1_Ele", screen="Paragraph"
)
sps.save_figure(fig, "scanpath.html")
```

```
scanpath-studio render --sample \
  -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph -o scanpath.html
```

For your own files, use the [data loaders](https://lacclab.github.io/scanpath-studio/dev/guides/loading-data/#load-and-inspect-in-code). The [figure options table](https://lacclab.github.io/scanpath-studio/dev/api/#figure-options) lists every figure setting with its Python keyword and CLI flag. For more CLI examples, see [Common tasks](https://lacclab.github.io/scanpath-studio/dev/cli/#common-tasks).

The [gallery](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md) shows how to make heatmaps, comparisons, replays and other figures in the app, the CLI and Python. For batch export and GIF or MP4 replays, see [Export and share](https://lacclab.github.io/scanpath-studio/dev/guides/exporting/index.md).

## Back up your work

You can save each of these to a file and load it again:

| What                                       | Where                                                                    |
| ------------------------------------------ | ------------------------------------------------------------------------ |
| figure settings                            | **Share** → **Settings file**                                            |
| annotations on trials, fixations and words | **Data Management** → **Current dataset** → **Annotations** → **Export** |
| column mapping and recording setup         | **Edit dataset** → **Download setup file**                               |
| saved figure designs                       | **My presets** → **Export**                                              |

Keep your source data alongside these files, and load the same dataset before restoring them. In the desktop app or a local install, the app also keeps your datasets, annotations and designs between sessions. See **Data Management** → **Saved work → Your session**.
