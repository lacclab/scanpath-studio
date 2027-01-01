---
description: "Batch-export scanpath figures, replay videos and data tables for every selected eye-tracking trial as one ZIP."
---

# Export every trial

Build a ZIP of figures, replay videos and data tables for a set of trials.

Before you start, switch to **Full** at the top of the :material/route:
**Scanpath View** ([Essentials and Full](../../guides/scanpath-visualization/index.md#essentials-and-full)).

1. [Set the figure's design](export-one-figure.md#1-choose-the-view) once.
   Each exported trial uses that design, without a comparison partner.
2. Open :material/file_export: **Export → Export bundle → Trials to include**.
   Choose **All filtered trials** to keep your selection. **This trial**,
   **All trials of one participant** and **All trials of one text** narrow it
   further. **All trials, ignoring filters** includes trials you filtered out.
3. Under **Figures**, choose the formats. For a video of each trial's replay, choose
   **MP4** or **GIF** under **Videos**. Under **Also include**, choose the tables and their
   **Table format**. Check the **File path pattern**. To edit individual
   layers later, turn on **Layers as separate files**.
4. Open **Preview bundle contents** to check the readings, file names and
   table columns. Click **Build export**, download the ZIP and inspect a figure
   or video. If any figures, layers or videos failed, keep the same data and
   settings open and choose **Retry failed files**.

The videos play with the **Playback settings** in **Plot controls**, such as the
speed. Videos take much longer than figures, so the panel estimates the time before
you start. [Videos of many trials](../../guides/exporting/index.md#videos-of-many-trials)
has the details.

For PNGs, turn on **Smaller PNG files** to reduce file size at the same resolution.
This adds encoding time. Images over 16.8 megapixels use the standard encoding
to limit memory use. Outside the app, `scanpath-studio render --compact-png`
and `save_figure(..., compact_png=True)` do the same for one figure and its
layers. **PNG scale** controls resolution separately. A scale of 1
writes one pixel per figure pixel, and the default scale of 2 doubles both dimensions.

Large bundles are kept on temporary disk and download as one ZIP in a new tab.
Keep the Export panel open until the download finishes. If your browser cannot
stream the ZIP, the download page offers numbered parts and instructions for joining them.

<video class="sps-shot" controls muted loop playsinline preload="none"
       poster="../../../assets/workflows/export-bundle_poster.webp" data-autoplay
       aria-label="Exporting every trial's figures and tables as one zip">
  <source src="../../../assets/workflows/export-bundle.mp4" type="video/mp4">
</video>

*Exporting figures and tables for the sample data's trials. The build is
sped up in this recording.*

Keep each trial's `plot_config.json` for the design, `README.md` for the build
details and `index.csv` for the file list and failures. Keep your original data
and record its version and the selected trial filters separately.

To run the same export from a script, copy **Code for this bundle** below
**Preview bundle contents**. [Code for a bundle](../../guides/exporting/index.md#code-for-a-bundle)
says what it includes.
