# Across the experiment

Mean total fixation duration per paragraph word across one participant’s trials in the sample data. Each point is one trial. The sample data holds only part of the session.

1. Open your data in the **Corpus Analysis** view and select **Participants**.
1. Choose a participant and select **Open participant profile**. In **Chart settings**, set **View** to **Per-trial trend**.
1. Choose a reading measure your data provides, and **Mean** in **Aggregate**. The horizontal axis is the trial order from the data’s `trial_index` or `TRIAL_INDEX` column. Without one, the app orders the trials by fixation time, or as listed.

[Follow the progression tutorial](https://lacclab.github.io/scanpath-studio/dev/tutorials/corpus-analysis/progression-over-time/index.md)

Download the [trial means](https://lacclab.github.io/scanpath-studio/dev/gallery/across-experiment/trend.parquet) and run this command in the download folder to redraw the chart above.

```
scanpath-studio corpus --input trend.parquet --kind trend \
  --x-axis-title "Recorded trial order" \
  --measure-label "Mean total fixation duration per word (ms)" \
  --chart-title "Across the experiment · Participant A" \
  --width 1000 --height 450 --font-size 18 --font-family Arial -o trend.html
```

For your own chart, open **Code for this chart** below the trend and choose **Download code and data (.zip)**.

The [Python script](https://lacclab.github.io/scanpath-studio/dev/gallery/across-experiment/across-experiment.py) calculates the trial means from the sample data and draws the same chart.

```
import scanpath_studio as sps

from scanpath_studio.analysis.aggregation import metric_by_trial_index
from scanpath_studio.dataio.data import derive_trial_index

words, _ = sps.load_sample_data(names="canonical")
reader = words[
    (words["participant_id"] == "l37_273") & (words["screen_id"] == "Paragraph")
].copy()
reader["trial_index"] = derive_trial_index(reader)
trend = metric_by_trial_index(reader, "total_fixation_duration_ms")
fig = sps.plot_corpus_figure(
    trend,
    kind="trend",
    x_axis_title="Recorded trial order",
    measure_label="Mean total fixation duration per word (ms)",
    chart_title="Across the experiment · Participant A",
    canvas_width=1000,
    base_font_size=18,
    font_family="Arial",
    height=450,
)

sps.save_figure(fig, "across-experiment.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
