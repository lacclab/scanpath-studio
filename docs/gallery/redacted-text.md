---
title: "Redacted text"
description: "Hide the stimulus text behind a block over each word's letters, keeping the layout of the text, with app, CLI and Python instructions."
hide:
  - navigation
  - toc
---

# Redacted text

Redaction replaces each word with a rounded block and hides the stimulus
words in tooltips. Other tooltip fields can still contain text.

```python exec="true" html="true"
from gallery_examples import gallery_figure

print(gallery_figure("redacted-text"))
```

=== "In the app"

    1. In the :material/route: **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
    2. Open :material/article: **Stimulus → Text** and tick **Redact**. The blocks use the text color. Turn off **Stimulus image** if it shows the passage. Before sharing HTML, check **Figure → Hover fields** for other columns that reveal words.

    [Try it online](https://scanpath-studio.streamlit.app) · [All controls](../guides/scanpath-visualization/controls.md)

=== "CLI"

    ```bash
    scanpath-studio render --sample \
      -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
      --redact-text --highlight-column '' \
      -o redacted-text.html
    ```

=== "Python"

    ```python exec="true"
    from gallery_examples import gallery_python

    print(gallery_python("redacted-text"))
    ```

[← All examples](../gallery.md)
