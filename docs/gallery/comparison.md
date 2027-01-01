---
title: "Two participants"
description: "Two participants' scanpaths over the same text on one canvas, to compare their eye movements, with Python and CLI code."
hide:
  - navigation
  - toc
---

# Two participants

Two complete readings of a shorter text, labeled Participant A and Participant B.

```python exec="true" html="true"
from gallery_examples import gallery_figure

print(gallery_figure("comparison"))
```

=== "In the app"

    1. In the :material/route: **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
    2. Under **Modes**, turn on :material/compare: **Compare trials**. In **Trial B**, choose another participant’s reading of the same text.
    3. In **Compare settings**, set **Layout** to **Overlay** and name the two readings under **Reading labels**. To compare the complete readings, keep the **Index range** of both scanpaths at the full range, under :material/filter_list: **Filters & highlights** ▾ → **Reading A** and **Reading B**.
    4. In :material/aspect_ratio: **Figure** → **Screen & framing**, tick **Crop to data**. Under **Margins and border color**, untick the automatic margin and enter 50 px.
    5. Under **Legends** → **Legend position and style**, set **Compare (A/B)** to **Top center, outside** and **Side by side**, with text size 24.

    [Try it online](https://scanpath-studio.streamlit.app) · [All controls](../guides/scanpath-visualization/controls.md)

=== "CLI"

    ```bash
    scanpath-studio render --sample \
      -p l37_273 -t l37_273_2_2_4_Ele --screen Paragraph \
      --compare-participant l7_183 --compare-trial l7_183_2_2_4_Ele --compare-screen Paragraph \
      --compare-legend --label-a "Participant A" --label-b "Participant B" \
      --legend compare=top-center-outside,side-by-side,24 \
      --crop-to-data --crop-margin 50 \
      --highlight-column '' \
      -o comparison.html
    ```

=== "Python"

    ```python exec="true"
    from gallery_examples import gallery_python

    print(gallery_python("comparison"))
    ```

[← All examples](../gallery.md)
