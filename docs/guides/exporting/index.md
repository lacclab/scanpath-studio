---
description: "Export eye-tracking figures as PNG, SVG or animated replays, export many trials at once, and share a view as a link or as Python and CLI code."
---

# Export and share

Save a figure, export many trials at once, or reuse a view in the app or in code.

## In the app

| Goal | Where |
| --- | --- |
| Save the figure or replay on screen | :material/file_export: **Export** → **Current figure** |
| Prepare a figure for a paper or slide | :material/file_export: **Export** → **Prepare figure for export** |
| Reopen a figure you saved | :material/file_export: **Export** → **Saved figures** |
| Export many trials' figures, replay videos and tables | :material/file_export: **Export** → **Export bundle** |
| Get the code that exports many trials | :material/file_export: **Export** → **Export bundle** → **Code for this bundle** |
| Share a view or copy its code | :material/share: **Share** → **Link** or **Code** |
| Reuse the figure settings | :material/palette: **My presets**, or :material/share: **Share** → **Settings file** |

To export multiple trials, switch to Full and open **Export bundle**.
Essentials offers **Current figure** for the figure or replay on screen.

For step-by-step instructions, see the [export tutorials](../../tutorials/exporting-figures/index.md).

## Prepare a paper figure or slide

Open **Scanpath → Export → Prepare figure for export**. The preview shows the current reading, comparison or replay still. For a corpus chart, open **Prepare figure for export** directly beneath the chart. Choose **Download PNG** for a slide or document, or switch the file format to SVG, PDF, TIFF or HTML. Click **Download HTML**, then **Save offline editor** below the preview to save the edited figure and its plotted data in a page you can reopen offline.

- **Crop** lets you draw a rectangle, select a word span when words are available, or use the scanpath’s current zoom. Under **Label events**, pin a fixation or saccade and drag its label into position.
- **Caption and description** suggests a caption and alternative text. Edit them, download both as text, or include the caption below the artwork.
- For a replay, **Replay clip** lets you choose the interval, speed and poster frame. **Prepare MP4 and poster** produces a ZIP with the clip, poster and editable file. Rendering PDF or video in the app requires Chromium on the server.
- When a journal specifies dimensions, open **Print settings** to set the width, resolution or minimum text size. In Full mode on the Scanpath View, **Use this size for batch export** prints each bundle figure at the prepared artwork’s width and resolution; the crop, labels and caption stay with the prepared figure.

To let a coauthor revise your crop, labels or caption, choose **Save or open**
→ **Download editable file**. The file includes plotted data, tooltip fields
and embedded images. If it contains several figures, it preserves their
layout. A Share link opens the editor on the source view.

You can also save a copy on this device. Reopen saved figures in the editor
or under **Scanpath View → Export → Saved figures**. To open an editable
file, use **Save or open** or **Share → Settings file**.

## Reproduce a coauthor's results

The installed package includes a fictional three-reader study, its raw tables,
recording setup, one tagged exclusion, figure settings and a cohort recipe.
To work through it in an empty folder, copy the example and follow its README.

```sh
python -c "from importlib.resources import files; from shutil import copytree; copytree(files('scanpath_studio') / 'sample_data' / 'coauthor', 'canal-study')"
```

The commands recreate a figure and a two-word results table. A checksum from
the original release lets the recipient verify the table byte for byte.

## Cite what you export { #cite }

Files saved through **Export** include citation information in their metadata.
To add a visible credit to the figure, use **Figure** → **Title & labels** → **Credit**.

- :material/format_quote: **Cite**, in **Export** and in
  :material/share: **Share** → **Code**, gives a one-line figure credit, the
  APA reference and BibTeX, and `.bib` and `.ris` files for Zotero, Mendeley or
  EndNote. For the sample data or a public dataset, it cites the corpus too.
- Each export bundle includes `CITATION.bib` and citation instructions in `README.md`.
- **Figure** → **Title & labels** → **Credit** adds a small *Made with Scanpath Studio*
  line under the plot, for a figure shared without its caption. In code, pass
  `show_credit=True`, or `--credit` to `render`.
- In code, [`cite`][scanpath_studio.api.cite] and `scanpath-studio cite` print
  the citation.

<video class="sps-shot" controls muted loop playsinline preload="none"
       poster="../../assets/workflows/share-link_poster.webp" data-autoplay
       aria-label="Copying a link that reopens the same trial and design">
  <source src="../../assets/workflows/share-link.mp4" type="video/mp4">
</video>

On the original computer, a link still finds an imported dataset after
you rename it. On another computer, import the same tables with the same
mapping under the name in the link. Repeat this for each imported dataset
in a comparison. If the link includes a table check, the app verifies that
the recordings match. See [what the recipient needs](../scanpath-visualization/controls.md#under-the-plot).

## Reproduce a figure { #from-the-app-to-a-script }

For a **Corpus Analysis** chart, open [**Code for this chart**](../corpus-workspace/index.md#redraw-a-chart-in-code)
below the figure to download its Python and CLI scripts together with the
chart data.

In **Scanpath View**, choose **Share → Code → Recreate the figure**.
Copy **Python** into a script or notebook, or **CLI** into a terminal.
For imported data, replace the placeholder paths with your own before
running the code.

The code includes your column mapping and the settings that affect this
view. For example, a comparison uses each scanpath’s fixation color for
its index numbers. Select **Show every option** to include the other
figure settings.
[Render in code](../scanpath-visualization/index.md#render-in-code) shows a minimal example.

For a PNG at print size, pass `width_mm` and `dpi` to `save_figure`, or
`--width-mm` and `--dpi` to `render`. For a size in pixels, pass `width`,
`height` or both (`--width`, `--height`): the whole figure is enlarged or shrunk,
text included, so `width=2560, height=1440` draws a 2560 × 1440 screen at its
own size. To edit the layers in a vector editor,
save each layer to a separate file with `save_figure_layers` or
`render --separable-layers`. In the app's export bundle, this is
**Layers as separate files**.

Choose **Code** → **Open it in the app** to reopen the same view as
**Share** → **Link**. A comparison keeps the readings, screens, labels and
layout that the link carries, along with the title, caption and font.
The command starts the app if needed. The Python code opens the view in a
running app.

Edit the participant and trial to step through readings from a script.
The compact code uses the link's version of the default settings.
**Show every option** lists those settings individually. Both versions
need the same data. For an imported dataset, send the files and the setup
file from **Edit dataset** so the recipient can add it to their app. See
[`app_link`][scanpath_studio.api.app_link] and [`open`](../../cli.md#open).

## Batch export { #batch-pattern }

In **Export bundle → Trials to include**, choose **All filtered trials** to
export the current selection. **This trial**, **All trials of one participant**
and **All trials of one text** use that same selection. Only **All trials,
ignoring filters** includes trials hidden by the trial filters. To group
readings of one text across trials, map **Text ID** in Fixations or Words.
Otherwise the app uses the trial ID as the text ID.

Open **Preview bundle contents** to check the readings, filenames and
table columns. Even when you redact the figure, **Word measures** tables
can contain the original words. If you include annotations and select
specific screens, the bundle keeps notes on those screens and their
parent trials.

When you export all screens, rows with no Screen ID are included once in the
trial’s tables. Selecting specific screens includes only rows assigned to those
screens. A screen with raw gaze alone has its own sample table.

If a figure or video fails, the download includes the files that succeeded. With the same data
and settings still open, choose **Retry failed files**. The app retries each
missing format or layer and keeps the successful files. If it could not split a figure
into layers, it tries that step again. Check `index.csv` for any files that still failed.
Stopping a retry leaves the previous download available.

CSV bundles include `columns.json` and an editable `read_csv.R`. In R, set
the working directory to the extracted bundle and run `source("read_csv.R")`
with the jsonlite package installed. The example preserves reader IDs such as
`01` and `1` as text. A blank measurement becomes `NA` and zero stays zero.

### Videos of many trials { #videos-of-many-trials }

Under **Export bundle** → **Videos**, choose **MP4**, **GIF** or both to add a video of
each trial's replay, `replay.mp4` or `replay.gif`, beside its figures. A trial with
several screens gets one video per screen; use **Screens** to export only some of them.
To export videos alone, clear the formats under **Figures**.

The videos play with the **Playback settings** in **Plot controls**: the speed, the
trail, the spotlight and the frame timing. Turn on **Playback** to change them.
**Resolution** and **Frame cap** work as they do for
[one replay](#replays-as-gif-or-mp4). Creating videos requires Chrome, Chromium or Edge.

Each frame is drawn separately, so videos take much longer than figures. The panel
estimates the time before you start and counts frames while it works. For a quicker
export, choose fewer trials or a coarser **Smoothness**.
On a server that other people can reach, such as the web application, the videos of one
export can take at most about 15 minutes by that estimate.

A trial that can't be replayed has no video, and `index.csv` gives the reason. A trial
without recorded start times is replayed at estimated ones only if you chose **Replay
with estimated times** for the replay on screen; `index.csv` then says so.

From Python, set `include_mp4` or `include_gif` in `ExportOptions` and pass the
playback options to `export_bundle`. From the CLI, add `mp4` or `gif` to
`export --formats`. Both draw every frame unless you set `video_frame_cap` or
`--frame-cap`.

### Code for a bundle { #code-for-a-bundle }

To export the same bundle from a script, open **Code for this bundle** under
**Preview bundle contents** and copy the Python or CLI code. It holds the
figure's settings, the trials you chose, the formats, the tables and the file
names, and follows them as you change them. If a filter leaves out some trials,
the code lists the ones that remain. For a dataset you imported, replace the
placeholder file paths with your own. A note names what the code can't repeat,
such as a drift correction or fixations you selected in the figure.

The Python code calls [`export_bundle`](../../api.md#export-bundles) and the
command is [`scanpath-studio export`](../../cli.md#export). The command loads
the sample data and your own tables; a public dataset has Python code only. To save figures one at a time instead, loop over the trial list.

??? example "Python: one HTML figure per trial"

    ```python
    from pathlib import Path

    import scanpath_studio as sps

    words, fixations = sps.load_sample_data()
    out = Path("figures")
    out.mkdir(exist_ok=True)

    for pid, tid in sps.list_trials(words, fixations).itertuples(index=False):
        # Each demo reading has several screens; this saves its paragraph.
        fig = sps.plot_scanpath(words, fixations, pid, tid, screen="Paragraph")
        sps.save_figure(fig, out / f"{pid}_{tid}.html")
    ```

    Use the [data loaders](../loading-data/index.md#load-and-inspect-in-code)
    for your own files. The CLI's `render` writes one trial per run.

## Replay export { #replays-as-gif-or-mp4 }

With :material/movie: **Replay** selected, **Export** → **Current figure** saves the
replay as HTML, GIF or MP4. HTML preserves the player, including sample and fixation stepping. Choose the step source beside the arrows to inspect a gaze sample’s coordinates and recorded timestamp, a tracking-loss row, or a fixation’s duration and assigned word.

GIF and MP4 capture the gaze display selected in Playback settings. A frame contains the current point, the chosen trail, or all samples reached by its recording time. A frame cap can skip short-lived positions between frames. **Sampled preview** affects only interactive drawing. Movies use every visible sample at each exported time, and a saved HTML replay opens at full detail. The raw gaze table in a bundle retains the recorded rows, including tracking loss.

In Python, give `save_figure` a replay and a `.gif` or `.mp4` path. On the
command line, use `render --animate` with a matching output name. The app’s
**Resolution** corresponds to `scale` in Python or `--scale` in the CLI.
The default of 1 keeps the on-screen dimensions.

For replays longer than 250 frames, the app enables **Frame cap** by
default. The clip lasts just as long but uses fewer frames. Python and
the CLI render every frame by default. To match the app’s limit, pass
`frame_cap=250` in Python or `--frame-cap 250` on the command line.

??? example "Python: save a GIF or MP4"

    ```python
    import scanpath_studio as sps

    words, fixations = sps.load_sample_data()
    replay = sps.animate_scanpath(
        words, fixations, "l37_273", "l37_273_2_1_1_Ele", screen="Paragraph"
    )
    sps.save_figure(replay, "replay.mp4")
    ```

    Use a `.gif` filename for GIF output.

[Export setup and troubleshooting](../../faq.md#export-fails) ·
[Python save options](../../api.md#save) · [CLI options](../../cli.md#common-tasks)
## Proof two manuscript panels

In **Compare**, choose two readings with the same screen dimensions and a
side-by-side or stacked layout. In **Export → Current figure → Manuscript
panel proof**, enter the total print width. The proof shows the resulting
label sizes in points and the numeric color limits shared by the two panels.
Use the Fixations or Heatmap controls to choose your own limits.

**Prepare manuscript SVG** provides the lettered vector panels at that
physical width. **Save panel settings** preserves their order, styles, width
and selected limits. Open the settings file in **Share → Settings file**, replace
one reading and prepare the revised SVG.
