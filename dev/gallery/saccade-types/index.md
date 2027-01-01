# Saccade types

Forward movements, skips, refixations, return sweeps and regressions.

ForwardSkipRefixationReturn sweepRegressionOff the text

1. In the **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
1. In **Saccades** → **Color**, choose **By type**.
1. To match this example, open **Figure** → **Legends** and untick **Show** for **Saccade types**. This page shows the color key below the figure.

[Try it online](https://scanpath-studio-dev.streamlit.app) · [All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md)

```
scanpath-studio render --sample \
  -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --saccade-color-by-type --no-show-saccade-type-legend \
  --highlight-column '' \
  -o saccade-types.html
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
    saccade_color_mode="By type",
    show_saccade_type_legend=False,
)

sps.save_figure(fig, "saccade-types.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
