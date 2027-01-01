---
title: "Reading schematic"
description: "A schematic of a reading for papers and talks: fixations snapped to words and saccades drawn as arcs, with Python and CLI code."
hide:
  - navigation
  - toc
---

# Reading schematic

A hand-drawn two-line text, with one fixation per word in reading order:
The → cat → sat → on → the → mat. Fixations sit on the lines and saccades are arcs.

```python exec="true" html="true"
from gallery_examples import gallery_figure

print(gallery_figure("illustration"))
```

=== "In the app"

    1. Load your Words and Fixations tables, or the example <a href="words.csv" download>words</a> and <a href="fixations.csv" download>fixations</a>. For the example, set **Recording setup** → **Screen** to **I know it**, 450 × 340 px.
    2. In the :material/route: **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
    3. In :material/blur_on: **Fixations** ▾, open **Position on the text** and tick **Snap to line** and **Fixation index** → **Show**. In :material/arrow_outward: **Saccades** → **Line and arrow appearance** → **Shape**, choose **Arc**.
    4. In :material/aspect_ratio: **Figure** → **Title & labels** → **Illustration label**, enter “Illustration · hand-drawn” in **Label text**.

    [Try it online](https://scanpath-studio.streamlit.app) · [All controls](../guides/scanpath-visualization/controls.md)

=== "CLI"

    Download the example <a href="words.csv" download>words</a> and <a href="fixations.csv" download>fixations</a> into the same folder.

    ```bash
    scanpath-studio render --words words.csv --fixations fixations.csv \
      -p synthetic -t synthetic_2line_demo \
      --canvas 450x340 --snap-fixations --saccade-arcs --fixation-index \
      --illustration-text "Illustration · hand-drawn" \
      --highlight-column '' -o illustration.html
    ```

=== "Python"

    ```python exec="true"
    from gallery_examples import gallery_python

    print(gallery_python("illustration"))
    ```

[← All examples](../gallery.md)
