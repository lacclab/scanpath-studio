---
title: "Scanpath replay"
description: "An animated replay of a reading, fixation by fixation in reading order, exportable as GIF or MP4, with Python and CLI code."
hide:
  - navigation
  - toc
---

# Replay

Replay a reading in fixation order. Press **▶ Play** above the text to start
this example, **⏸ Pause** to stop, or drag the time slider to inspect a moment.
The example shows the first forty fixations at twice the recorded speed.

```python exec="true" html="true"
from gallery_examples import gallery_figure

print(gallery_figure("replay"))
```

=== "In the app"

    1. Open your data in the :material/route: **Scanpath View** and pick a trial in **Select trial**.
    2. Choose :material/movie: **Replay** under **Presets**. If start times are missing, choose **Replay with estimated times** to continue with estimated timing. Switch to **Full**. In :material/filter_list: **Filters & highlights → Fixations**, set **Index range** to 1–40.
    3. In **Playback settings** → **Speed**, choose **×2**, then press **▶ Play** above the plot. Use **⏸ Pause** or the time slider to inspect the reading.
    4. Save the replay from :material/file_export: **Export** → **Current figure**.

    [Try it online](https://scanpath-studio.streamlit.app) · [All controls](../guides/scanpath-visualization/controls.md)

=== "CLI"

    ```bash
    scanpath-studio render --sample \
      -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
      --animate --fixation-index-range 1:40 --playback-speed 2 \
      --highlight-column '' \
      -o replay.html
    ```

=== "Python"

    ```python exec="true"
    from gallery_examples import gallery_python

    print(gallery_python("replay"))
    ```

[← All examples](../gallery.md)
