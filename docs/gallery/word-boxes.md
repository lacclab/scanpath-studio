---
title: "Word-box heatmap"
description: "An eye-tracking heatmap of the fixation time in each word box, with the app controls and the Python and CLI code that make it."
hide:
  - navigation
  - toc
---

# Word-box heatmap

Fixation time within each word box.

```python exec="true" html="true"
from gallery_examples import gallery_figure

print(gallery_figure("word-boxes"))
```

=== "In the app"

    1. In the :material/route: **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
    2. Turn on :material/local_fire_department: **Heatmap**. In **Heatmap** ▾ → **Style**, choose **Word boxes**. Keep **Color** → **By** at **Duration (ms)**.
    3. Turn off :material/blur_on: **Fixations** and :material/arrow_outward: **Saccades**, and keep :material/article: **Stimulus** on.

    [Try it online](https://scanpath-studio.streamlit.app) · [All controls](../guides/scanpath-visualization/controls.md)

=== "CLI"

    ```bash
    scanpath-studio render --sample \
      -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
      --heatmap --heatmap-style word-boxes --no-fixations --no-saccades \
      --highlight-column '' \
      -o word-boxes.html
    ```

=== "Python"

    ```python exec="true"
    from gallery_examples import gallery_python

    print(gallery_python("word-boxes"))
    ```

[← All examples](../gallery.md)
