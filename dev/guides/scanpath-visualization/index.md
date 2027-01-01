# Scanpath visualization

1. Views and Help.
1. The **Essentials | Full** switch ([below](#essentials-and-full)).
1. The trial control bar: dataset, trial, screen, sort (⇅) and filter ().
1. The trial's summary.
1. The figure.
1. Plot controls.
1. The tabs: Annotations, Stimulus & context, Comparisons, Export and Share.

In the **Scanpath View**, a reading is one participant’s trial. Pick a reading above the plot. For a trial with several screens, choose one in **Screen**. Use **Compare trials** to add other readings.

Looking for a specific button?

[All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md) lists every button and setting on this view, menu by menu, with a picture of each menu. Search it for what you want to change, such as *saccade color* or *legend position*.

## Essentials and Full

The Scanpath View opens in **Essentials**, with the main controls for exploring a reading. Switch to **Full** in the top bar whenever you want more options. The app remembers your choice in this browser.

Essentials shows:

- the dataset and trial pickers with **◀ ▶**;
- the plot, which starts with a replay on a new visit;
- the **Replay** tile, five static views and the **Palette** tiles;
- **Undo**, **Redo** and **Reset** at the foot of the plot controls;
- the **Export** tab, for the figure on screen, and **Share**.

Use **More** to see what **Full** adds and choose **Switch to Full**. Switching back to **Essentials** keeps the view, palette and trial filters. If trials are missing, check **Filtered** below the trial picker. Use **Clear filters** in either mode to restore all trials, or switch to Full and edit individual filters with . An active comparison keeps its switch in Essentials. In **Help → Task guides**, guides that need Full offer **Open in Full** when you’re in Essentials. **Corpus Analysis** and **Data Management** work the same in both modes.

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

**Gaze over time** shows elapsed seconds on the horizontal axis and the fixation’s horizontal screen position in pixels on the vertical axis. A flat segment lasts as long as the fixation. A step up means the next fixation landed farther right. A step down means it landed farther left. Whether that movement goes forward in the text depends on the reading direction and line breaks.

To chart word numbers instead of pixels, open **Axes** and set **Axis layout** to **Word number over time**. With **Raw gaze** on, each gaze sample is drawn on the word whose box it falls in, and so is each fixation your data gives no Word ID. Those outside every word box are not drawn, and a note under the figure counts them.

Choose **Replay** to watch the reading on the text. Choose **Gaze over time** to return to the chart or **Custom** to restore your last edited figure.

| Section                  | What it controls                                                                                             |
| ------------------------ | ------------------------------------------------------------------------------------------------------------ |
| **Presets**              | choose one: **Replay**, **Scanpath**, **Heatmap**, **Illustration**, **Gaze over time** or **Custom**        |
| **My presets**           | save a named preset, apply it to another reading, or share it                                                |
| **Palette**              | choose **Colorblind-safe**, **Grayscale**, or **High contrast**                                              |
| **Compare trials**       | Choose reading B, then add C and D if needed. Compare up to four readings in separate panels or on one plot. |
| **Playback settings**    | set playback speed, autoplay, and frame quality                                                              |
| **Fixations**            | the fixation markers: color, shape and size, and the fixation index                                          |
| **Saccades**             | the saccade lines and arrows, in one color, by direction or by saccade type                                  |
| **Stimulus**             | the text (or redacted blocks), highlighted words, the stimulus image, the font and the background            |
| **Word boxes**           | each word's box: outline and fill, color and opacity                                                         |
| **Heatmap**              | where fixations concentrate, by fixation count or duration                                                   |
| **Raw gaze**             | the gaze samples as recorded                                                                                 |
| **Filters & highlights** | which fixations and saccades are drawn, and which stand out                                                  |
| **Axes**                 | chart presets, X and Y fields, and the coordinate grid                                                       |
| **Figure**               | screen framing, title and labels, hover fields and legends                                                   |

[All controls → Plot controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/#plot-controls) describes every setting in each menu.

The default settings follow common recommendations for scientific figures: colors that readers with color blindness can tell apart, color scales that go steadily between light and dark, and the same size and color scales for all scanpaths in a figure ([Wilke, 2019](https://clauswilke.com/dataviz/); [Crameri et al., 2020](https://doi.org/10.1038/s41467-020-19160-7)). They are a starting point that you can adapt to your needs.

\[!\[

\](../../assets/workflows/plot-controls_poster.webp)\](../../assets/workflows/plot-controls.mp4)

## Under the plot

| Tab                    | What it is for                                                                                                                                                                                                               |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Annotations**        | Star, tag or write a note about a trial or one screen. Use **Whole trial** for a star or tag you want to filter by.                                                                                                          |
| **Stimulus & context** | The trial's context, such as its title, question and answers, and its highlighted word spans.                                                                                                                                |
| **Comparisons**        | Find trials that share a field value, such as the same Text ID. View matches in a grid or overlay compatible readings. To pick readings yourself, use **Compare trials** in Plot controls.                                   |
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

Keep the original tables with these files. On another computer, use the setup file when you import the tables, then restore the annotations and figure settings for that dataset. In the desktop app or a local installation, open **Data Management → Dataset library** and look below the table to check whether the app saves your session.
