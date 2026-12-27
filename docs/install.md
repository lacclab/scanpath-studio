---
description: "Download Scanpath Studio for Windows, macOS or Linux, install it with pip, or try the eye-tracking visualization demo in the browser, then draw a first scanpath."
---

# Get started

## Install { #install }

<div class="grid cards sps-install-options" markdown>

- :material-monitor:{ .lg .middle } **Desktop app** <span class="sps-install-badge">Recommended</span>

    No coding required. Your data stays on your computer.

    [:fontawesome-brands-apple: macOS](https://github.com/lacclab/scanpath-studio/releases/latest/download/ScanpathStudio-macos-arm64.dmg){ .md-button .md-button--primary }
    [:fontawesome-brands-windows: Windows](https://github.com/lacclab/scanpath-studio/releases/latest/download/ScanpathStudio-windows-x86_64-setup.exe){ .md-button .md-button--primary }
    [:fontawesome-brands-linux: Linux](https://github.com/lacclab/scanpath-studio/releases/latest/download/ScanpathStudio-linux-x86_64.tar.gz){ .md-button .md-button--primary }


    ??? info "Setup details & other downloads"

        - macOS 14+, Apple silicon: open the DMG, drag to Applications, then launch.
          If blocked: System Settings → Privacy & Security → Open Anyway.
          Intel Mac or older macOS? Use Python below.
        - Windows: run the installer, then launch from Start.
          If SmartScreen warns: More info → Run anyway.
          A [portable ZIP](https://github.com/lacclab/scanpath-studio/releases/latest/download/ScanpathStudio-windows-x86_64.zip) is also available.
        - Linux: extract, then run `./ScanpathStudio/ScanpathStudio`.
        - Each release lists its downloads' checksums in `SHA256SUMS-desktop`.

        [All downloads](https://github.com/lacclab/scanpath-studio/releases/latest)

- :material-cloud-outline:{ .lg .middle } **Try online**

    Explore the sample data without installing anything.

    [Open online :material-arrow-right:](https://scanpath-studio.streamlit.app){ .md-button }

- :fontawesome-brands-python:{ .lg .middle } **Install with Python**

    Requires Python 3.11–3.15. Runs on your computer and opens in your browser.

    ```bash
    pip install scanpath-studio
    scanpath-studio
    ```

    On an ARM Windows PC, use x64 Python or the Windows installer.

</div>

## Try the Dev build

Stable is the published release on PyPI and the desktop downloads above.
Dev follows the changes merged into `main`. You can [open the Dev app](https://scanpath-studio-dev.streamlit.app)
or run it locally. In a separate Python environment with Git installed, run:

```bash
python -m pip install "git+https://github.com/lacclab/scanpath-studio.git@dev"
scanpath-studio
```

**Help** shows which channel you are running. Its release notes are in
**About & citation → App details**.

For a Git installation, the update command keeps your repository, requested
ref and package subdirectory. An install from an official release tag follows
the Stable channel for updates. If you selected a commit hash, choose the new
revision in your original install command when you are ready to move.

## Take a quick tour { #replay-a-sample-reading }

The online app opens a reading from the [sample data](guides/loading-data/index.md#choose-a-dataset)
on your first visit. An installed copy (the desktop app or `scanpath-studio`)
opens with no dataset, and the Scanpath View shows **Open your recordings**
where the scanpath would be: choose **Import files** to add your own
tables or **Draw a scanpath** to place fixations by hand. To look around first,
choose **Example study**, **Sample data** (downloaded once, about 13 MB) or
**Dataset library** on the line below them. After that, the app reopens the
dataset you last had open.

With the sample data open, choose **Take a quick tour** for six short cards: the replay and its fixations,
picking another reading, the presets, Export and Share, and the Essentials and
Full modes. Press **Pause**, then **Next fixation** to step through the
recording. You can take the tour again from **Help → Task guides**.

To work with your own recording, choose **Import my data** or follow
[Add your own data](guides/loading-data/index.md#add-your-own-data).

## Your first figure { #explore }

Choose a reading in the sample data to explore and save as an interactive figure.

<video class="sps-shot" controls muted loop playsinline preload="none"
       poster="../assets/workflows/design-presets_poster.webp" data-autoplay
       aria-label="Switching between Scanpath, Heatmap and Illustration designs">
  <source src="../assets/workflows/design-presets.mp4" type="video/mp4">
</video>

<div class="grid cards sps-first-figure" markdown>

- **1 · Open a reading**

    In the :material/route: **Scanpath View**, choose **Example study** in **Select dataset**
    (or on **Open your recordings** in an installed copy), or open **Sample data**
    from :material/database: **Data Management** → **Dataset library**
    (an installed copy downloads it the first time, about 13 MB).
    Then choose a reading in **Select trial**.

- **2 · Choose a view**

    Choose :material/local_fire_department: **Heatmap** to see where fixation time concentrates,
    or :material/timeline: **Scanpath** to follow the order of fixations.
    Both tiles sit under **Presets** in Essentials and Full.

- **3 · Save your figure**

    In the :material/file_export: **Export** tab under the plot, find **Current figure**.
    Set **Download format** to **HTML**, then click **⬇ Download HTML**.
    Open the saved file in your browser to zoom and hover over the figure.

</div>

## Next steps

<div class="grid cards" markdown>

- **[Bring your own data](guides/loading-data/index.md#add-your-own-data)**

    Import your recordings and check the column mapping.

- **[Prepare a figure](tutorials/exporting-figures/export-one-figure.md)**

    Choose a format and size for your paper or slides.

- **[Explore more views](gallery.md)**

    Try an example, then follow its app instructions or the [feature guides](guides/index.md).

- **[Work in code](guides/scanpath-visualization/index.md#render-in-code)**

    Reproduce a view in Python or with the CLI.

</div>
