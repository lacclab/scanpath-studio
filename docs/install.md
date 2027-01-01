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
    The online app processes uploads on its server. Use the desktop app to
    keep recordings on your computer.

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

On your first visit, the online app opens a reading from the
[sample data](guides/loading-data/index.md#choose-a-dataset). In the desktop
app or a local Python installation, choose **Sample data** under **Open your
recordings** in the Scanpath View. The first download is about 13 MB.

You can also choose **Import files** for your own tables, **Draw a scanpath**
to place fixations by hand or **Dataset library** to browse other datasets.
With session saving on, the app reopens your last dataset when you return.

With the sample data open, choose **Take a quick tour**. Press **Pause**,
then **›** (Next fixation) to see when each fixation began and how long it
lasted. The tour also shows how to switch readings, try presets, export and
share a figure, and switch between Essentials and Full. Reopen it from
**Help → Task guides**.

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

    In the :material/route: **Scanpath View**, open **Sample data** from
    **Select dataset** or **Open your recordings**. An installed copy downloads
    it once (about 13 MB). Pick a reading in **Select trial**, then choose
    **Paragraph** under **Screen**.

- **2 · Choose a view**

    Choose :material/local_fire_department: **Heatmap** to see where fixation time concentrates,
    or :material/timeline: **Scanpath** to follow the order of fixations.
    Both tiles sit under **Presets** in Essentials and Full.

- **3 · Save your figure**

    Under the plot, open :material/file_export: **Export** → **Current figure**.
    Set **Download format** to **HTML**. For offline use, tick **Self-contained HTML**.
    Click **⬇ Download HTML**, then open the file in your browser to zoom in
    and inspect the figure.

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
