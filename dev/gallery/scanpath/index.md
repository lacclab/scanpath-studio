# Scanpath

Fixations and saccades over the text.

1. Open your data in the **Scanpath View** and pick a trial in **Select trial**.
1. Under **Presets**, choose **Scanpath**. This shows **Fixations**, **Saccades** and **Stimulus** together.
1. Save the figure from **Export** → **Current figure**.

[Try it online](https://scanpath-studio-dev.streamlit.app) · [All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md)

```
scanpath-studio render --sample \
  -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --highlight-column '' \
  -o scanpath.html
```

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
pid, tid = "l37_273", "l37_273_2_1_1_Ele"
fig = sps.plot_scanpath(words, fixations, pid, tid, screen="Paragraph")

sps.save_figure(fig, "scanpath.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
