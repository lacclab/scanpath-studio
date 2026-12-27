# Across the experiment

Mean total fixation duration per paragraph word across one participant’s trials in the sample data. Each point is one trial. The sample data holds only part of the session.

1. Open your data in the **Corpus Analysis** view and select **Participants**.
1. Choose a participant and select **Open participant profile**. In **Chart settings**, set **View** to **Per-trial trend**.
1. Choose a reading measure your data provides, and **Mean** in **Aggregate**. The horizontal axis is the trial order from the data’s `trial_index` or `TRIAL_INDEX` column. Without one, the app orders the trials by fixation time, or as listed.

[Follow the progression tutorial](https://lacclab.github.io/scanpath-studio/dev/tutorials/corpus-analysis/progression-over-time/index.md)

The corpus CLI does not offer trial-order trends. Download the [Python recipe](https://lacclab.github.io/scanpath-studio/dev/gallery/across-experiment/across-experiment.py) and run:

```
python across-experiment.py
```

This uses the app’s aggregation and trend builder.

```
import scanpath_studio as sps

from scanpath_studio.analysis.aggregation import metric_by_trial_index
from scanpath_studio.dataio.data import derive_trial_index
from scanpath_studio.figures.corpus_figures import make_trend_figure

words, fixations = sps.load_sample_data(names="canonical")
reader = words[
    (words["participant_id"] == "l37_273") & (words["screen_id"] == "Paragraph")
].copy()
reader["trial_index"] = derive_trial_index(reader)
trend = metric_by_trial_index(reader, "total_fixation_duration_ms")
fig = make_trend_figure(
    trend,
    x_col="trial_index",
    x_label="Recorded trial order",
    y_label="Mean total fixation duration per word (ms)",
    title="Across the experiment · Participant A",
    canvas_width=1000,
    base_font_size=18,
    font_family="Arial",
    height=450,
    break_gaps=True,
)

sps.save_figure(fig, "across-experiment.html")
```

[← All examples](https://lacclab.github.io/scanpath-studio/dev/gallery/index.md)
