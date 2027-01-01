# Title, caption & legend

A figure ready for a slide or a paper. It has a title above the plot, a caption below it, the **Saccade types** legend down the right side and the **Fixation sizes** legend below the plot.

1. In the **Scanpath View**, pick a reading in **Select trial**. Switch to **Full** and choose **Scanpath** under **Presets**.
1. In **Saccades** → **Color**, choose **By type**.
1. In **Figure** → **Title & labels**, tick **Show title** and **Show caption**. Enter a title for your reading and a caption that explains the markers and colors. Under **Text size and color**, set each size, here 34 px and 20 px.
1. Under **Legends**, tick **Show** for **Fixation sizes**. Open **Legend position and style** and set **Saccade types** to **Right, outside** and **Fixation sizes** to **Bottom right, outside**, both with text size 18.
1. Under **Screen & framing**, tick **Crop to data**. Under **Margins and border color**, untick the automatic margin and enter 60 px.

[Try it online](https://scanpath-studio-dev.streamlit.app) · [All controls](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/index.md)

```
scanpath-studio render --sample \
  -p l37_273 -t l37_273_2_1_1_Ele --screen Paragraph \
  --saccade-color-by-type \
  --title "One participant, one article" --title-size 34 \
  --caption "Marker size: fixation duration. Line color: saccade type." --caption-size 20 \
  --show-duration-size-legend --legend saccades=right-outside,,18 --legend size-key=bottom-right-outside,,18 \
  --crop-to-data --crop-margin 60 \
  --highlight-column '' \
  -o title-caption-legend.html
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
    title="One participant, one article",
    title_font_size=34,
    caption="Marker size: fixation duration. Line color: saccade type.",
    caption_font_size=20,
    show_duration_size_legend=True,
    legend_layout={
        "saccades": {"position": "right-outside", "size": 18},
        "size_key": {"position": "bottom-right-outside", "size": 18},
    },
    fit_to_monitor=False,
    crop_margin=60,
)

sps.save_figure(fig, "title-caption-legend.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
