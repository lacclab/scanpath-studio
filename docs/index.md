---
title: "Eye-tracking scanpath visualization for reading research"
description: "Free, open-source software for visualizing eye movements in reading: scanpaths, fixations, saccades, gaze heatmaps and raw gaze over the text, from EyeLink, Tobii and other eye trackers."
hide:
  - navigation
  - toc
---

<div class="sps-home-hero" markdown>
<div class="sps-home-intro" markdown>
<div class="sps-home-brand" markdown>
<img src="assets/icon.png" alt="" width="56" height="56" />

# Scanpath Studio

</div>

<p class="sps-home-headline">See how people read.</p>

Explore eye movements in reading with this free, open-source app.
Try a sample recording online or open your own eye-tracking tables on your computer.

<div class="sps-buttons" markdown>
[:material-play-circle: Try online](https://scanpath-studio.streamlit.app){ .md-button .md-button--primary }
[:material-download: Download](install.md#install){ .md-button }
[:material-school: Tutorials](tutorials/index.md){ .md-button }
[:material-format-quote-open: Cite](about.md#cite-scanpath-studio){ .md-button }
</div>

</div>
<div class="sps-home-preview" markdown>

<video class="sps-shot" controls muted loop playsinline preload="metadata"
       poster="assets/app_demo_poster.webp" data-autoplay
       aria-label="Using Scanpath Studio: a replay, the Heatmap preset, a figure built layer by layer, saccade filters, redacted text, two participants side by side, Export and Share">
  <source src="assets/app_demo.mp4" type="video/mp4">
</video>

</div>
</div>

## From recording to publication

<div class="sps-home-workflows" markdown>

=== "First look"

    <video class="sps-shot" controls muted loop playsinline preload="none"
           poster="assets/workflows/essentials_poster.webp" data-autoplay
           aria-label="Start in Essentials">
      <source src="assets/workflows/essentials.mp4" type="video/mp4">
    </video>

    **Start in Essentials.** Pause the replay and step through the fixations. Under **Presets**, choose **Scanpath** to see the whole path or **Heatmap** to see how long the reader looked at each word. Switch to Full for more controls.

    [Essentials and Full :material-arrow-right:](guides/scanpath-visualization/index.md#essentials-and-full){ .md-button }

=== "Bring your data"

    <video class="sps-shot" controls muted loop playsinline preload="none"
           poster="assets/workflows/add-your-data_poster.webp" data-autoplay
           aria-label="Import your own recordings">
      <source src="assets/workflows/add-your-data.mp4" type="video/mp4">
    </video>

    **Import your own recordings.** Choose **Import files** and start with a Fixations, Words or Raw gaze table. You can add other tables and participant, trial or text metadata later.

    [Add your data :material-arrow-right:](guides/loading-data/index.md#add-your-own-data){ .md-button }

=== "Inspect & replay"

    ```python exec="true" html="true"
    from docs_support import first_sentence_replay

    print(first_sentence_replay())
    ```

    **Follow a reading.** Press **Play** or drag the slider to see how one reader moves through a sentence of the sample data.

    [Review a session :material-arrow-right:](tutorials/data-collection/check-a-session.md){ .md-button }

=== "Customize"

    <video class="sps-shot" controls muted loop playsinline preload="none"
           poster="assets/workflows/home-customize_poster.webp" data-autoplay
           aria-label="Preset tiles, palettes and plot controls">
      <source src="assets/workflows/home-customize.mp4" type="video/mp4">
    </video>

    **Make the view your own.** In Full mode, start with a design preset, pick a palette, then adjust each layer in Plot controls.

    [Explore plot controls :material-arrow-right:](guides/scanpath-visualization/controls.md){ .md-button }

=== "Filter & annotate"

    <video class="sps-shot" controls muted loop playsinline preload="none"
           poster="assets/workflows/home-filter-annotate_poster.webp" data-autoplay
           aria-label="Find the trials you need">
      <source src="assets/workflows/home-filter-annotate.mp4" type="video/mp4">
    </video>

    **Find the trials you need.** Filter by participant or condition. Star, tag and add notes to the readings you want to revisit.

    [Select trials for analysis :material-arrow-right:](tutorials/data-filtering/index.md){ .md-button }

=== "Compare trials"

    <video class="sps-shot" controls muted loop playsinline preload="none"
           poster="assets/workflows/home-compare_poster.webp" data-autoplay
           aria-label="Put readings side by side">
      <source src="assets/workflows/home-compare.mp4" type="video/mp4">
    </video>

    **Compare trials.** View two readers, conditions or datasets side by side. Check that the text, screen dimensions and word positions match before overlaying the scanpaths.

    [Compare two recordings :material-arrow-right:](guides/scanpath-visualization/controls.md#compare){ .md-button }

=== "Analyze a corpus"

    <video class="sps-shot" controls muted loop playsinline preload="none"
           poster="assets/workflows/corpus-analysis_poster.webp" data-autoplay
           aria-label="Go beyond a single trial">
      <source src="assets/workflows/corpus-analysis.mp4" type="video/mp4">
    </video>

    **Analyze a corpus.** Compare a measure from your Words table, such as total fixation duration, across texts, participants or groups. Plot it against a word feature such as word length.

    [Analyze a text :material-arrow-right:](tutorials/corpus-analysis/analyze-one-text.md){ .md-button }

=== "Export & share"

    <video class="sps-shot" controls muted loop playsinline preload="none"
           poster="assets/workflows/home-export-share_poster.webp" data-autoplay
           aria-label="Take the figure with you">
      <source src="assets/workflows/home-export-share.mp4" type="video/mp4">
    </video>

    **Take the figure with you.** Save figures, replays or a batch of trials. Share a view as a link, or copy its Python or CLI code.

    [Export your first figure :material-arrow-right:](tutorials/exporting-figures/export-one-figure.md){ .md-button }

</div>

More examples in the [plot gallery](gallery.md).

<div class="sps-home-links" markdown>

[Python & CLI](guides/scanpath-visualization/index.md#render-in-code) · [FAQ](faq.md) · [Cite Scanpath Studio](about.md#cite-scanpath-studio) · [Questions and feedback](about.md#questions-and-feedback)

</div>

<div class="sps-development-note" markdown>

Scanpath Studio was developed with AI assistance. As with any research
software, cross-check its results before you rely on them in published work.
[Report a bug](https://github.com/lacclab/scanpath-studio/issues/new?template=bug_report.md)
or [suggest an improvement](https://github.com/lacclab/scanpath-studio/discussions/new?category=ideas).

</div>
