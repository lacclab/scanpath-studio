# Reading schematic

A hand-drawn two-line text, with one fixation per word in reading order: The → cat → sat → on → the → mat. Fixations sit on the lines and saccades are arcs.

1. Load your Words and Fixations tables, or the example [words](https://lacclab.github.io/scanpath-studio/dev/gallery/illustration/words.csv) and [fixations](https://lacclab.github.io/scanpath-studio/dev/gallery/illustration/fixations.csv). For the example, set **Recording setup** → **Screen** to **I know it**, 450 × 340 px.
1. In the **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
1. In **Fixations** ▾, open **Position on the text** and tick **Snap to line** and **Fixation index** → **Show**. In **Saccades** → **Line and arrow appearance** → **Shape**, choose **Arc**.
1. In **Figure** → **Title & labels** → **Illustration label**, enter “Illustration · hand-drawn” in **Label text**.

[Try it online](https://scanpath-studio-dev.streamlit.app) · [All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md)

Download the example [words](https://lacclab.github.io/scanpath-studio/dev/gallery/illustration/words.csv) and [fixations](https://lacclab.github.io/scanpath-studio/dev/gallery/illustration/fixations.csv) into the same folder.

```
scanpath-studio render --words words.csv --fixations fixations.csv \
  -p synthetic -t synthetic_2line_demo \
  --canvas 450x340 --snap-fixations --saccade-arcs --fixation-index \
  --illustration-text "Illustration · hand-drawn" \
  --highlight-column '' -o illustration.html
```

```
import scanpath_studio as sps

from scanpath_studio.dataio.synthetic import make_synthetic_words

words = make_synthetic_words()
fixations = words[["participant_id", "trial_id", "text_id", "word_id"]].copy()
fixations["x"] = words["x"] + words["width"] / 2
fixations["y"] = words["y"] + words["height"] / 2
fixations["duration_ms"] = [100, 150, 120, 200, 90, 110]
fixations["timestamp_ms"] = (
    fixations["duration_ms"].cumsum() - fixations["duration_ms"]
)
fixations["order_in_trial"] = range(1, len(fixations) + 1)
fixations["pass_index"] = 1
pid, tid = "synthetic", "synthetic_2line_demo"
fig = sps.plot_scanpath(
    words,
    fixations,
    pid,
    tid,
    canvas_size=(450, 340),
    fixation_snap_to_line=True,
    saccade_render_mode="Arc",
    illustration_text="Illustration · hand-drawn",
    show_fixation_index=True,
    show_duration_size_legend=False,
)

sps.save_figure(fig, "illustration.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
