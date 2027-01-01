# Fixations by line

Fixations colored by their nearest text line.

1. In the **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
1. In **Fixations** → **Color**, choose **Text line (computed)**.
1. Keep **Saccades** and **Stimulus** on. Each fixation takes the color of the nearest line of word boxes.

[Try it online](https://scanpath-studio-dev.streamlit.app) · [All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md)

```
scanpath-studio render --sample \
  -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --color-by-line \
  --highlight-column '' \
  -o text-lines.html
```

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
pid, tid = "l37_273", "l37_273_2_1_1_Ele"
fig = sps.plot_scanpath(
    words, fixations, pid, tid, screen="Paragraph", color_by_line=True
)

sps.save_figure(fig, "text-lines.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
