# Redacted text

Redaction replaces each word with a rounded block and hides the stimulus words in tooltips. Other tooltip fields can still contain text.

1. In the **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
1. Open **Stimulus → Text** and tick **Redact**. The blocks use the text color. Turn off **Stimulus image** if it shows the passage. Before sharing HTML, check **Figure → Hover fields** for other columns that reveal words.

[Try it online](https://scanpath-studio-dev.streamlit.app) · [All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md)

```
scanpath-studio render --sample \
  -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --redact-text --highlight-column '' \
  -o redacted-text.html
```

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
pid, tid = "l37_273", "l37_273_2_1_1_Ele"
fig = sps.plot_scanpath(
    words, fixations, pid, tid, screen="Paragraph", redact_text=True
)

sps.save_figure(fig, "redacted-text.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
