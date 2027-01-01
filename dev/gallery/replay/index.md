# Replay

Replay a reading in fixation order. Press **▶ Play** above the text to start this example, **⏸ Pause** to stop, or drag the time slider to inspect a moment. The example shows the first forty fixations at twice the recorded speed.

1. Open your data in the **Scanpath View** and pick a trial in **Select trial**.
1. Choose **Replay** under **Presets**. If start times are missing, choose **Replay with estimated times** to continue with estimated timing. Switch to **Full**. In **Filters & highlights → Fixations**, set **Index range** to 1–40.
1. In **Playback settings** → **Speed**, choose **×2**, then press **▶ Play** above the plot. Use **⏸ Pause** or the time slider to inspect the reading.
1. Save the replay from **Export** → **Current figure**.

[Try it online](https://scanpath-studio-dev.streamlit.app) · [All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md)

```
scanpath-studio render --sample \
  -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --animate --fixation-index-range 1:40 --playback-speed 2 \
  --highlight-column '' \
  -o replay.html
```

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
pid, tid = "l37_273", "l37_273_2_1_1_Ele"
fig = sps.animate_scanpath(
    words,
    fixations,
    pid,
    tid,
    screen="Paragraph",
    fixation_index_range=(1, 40),
    playback_speed=2.0,
)

sps.save_figure(fig, "replay.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
