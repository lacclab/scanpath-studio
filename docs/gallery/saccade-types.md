---
title: "Saccade types"
description: "Saccades colored by type — forward movements, skips, refixations, return sweeps and regressions — over the text, with Python and CLI code."
hide:
  - navigation
  - toc
---

# Saccade types

Forward movements, skips, refixations, return sweeps and regressions.

```python exec="true" html="true"
from gallery_examples import gallery_figure

print(gallery_figure("saccade-types"))
```

=== "In the app"

    1. In the :material/route: **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
    2. In :material/arrow_outward: **Saccades** → **Color**, choose **By type**.
    3. To match this example, open :material/aspect_ratio: **Figure** → **Legends** and untick **Show** for **Saccade types**. This page shows the color key below the figure.

    [Try it online](https://scanpath-studio.streamlit.app) · [All controls](../guides/scanpath-visualization/controls.md)

=== "CLI"

    ```bash
    scanpath-studio render --sample \
      -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
      --saccade-color-by-type --no-show-saccade-type-legend \
      --highlight-column '' \
      -o saccade-types.html
    ```

=== "Python"

    ```python exec="true"
    from gallery_examples import gallery_python

    print(gallery_python("saccade-types"))
    ```

[← All examples](../gallery.md)
