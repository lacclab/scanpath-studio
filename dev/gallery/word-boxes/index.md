# Word-box heatmap

Fixation time within each word box.

1. In the **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
1. Turn on **Heatmap**. In **Heatmap** ▾ → **Style**, choose **Word boxes**. Keep **Color** → **By** at **Duration (ms)**.
1. Turn off **Fixations** and **Saccades**, and keep **Stimulus** on.

[Try it online](https://scanpath-studio-dev.streamlit.app) · [All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md)

```
scanpath-studio render --sample \
  -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --heatmap --heatmap-style word-boxes --no-fixations --no-saccades \
  --highlight-column '' \
  -o word-boxes.html
```

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
pid, tid = "l37_273", "l37_273_2_1_1_Ele"
fig = sps.plot_scanpath(
    words,
    fixations,
    pid,
    tid,
    screen="Paragraph",
    show_heatmap=True,
    heatmap_style="Word boxes",
    show_fixations=False,
    show_saccades=False,
)

sps.save_figure(fig, "word-boxes.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
