---
title: "Across the experiment"
description: "Follow reading time across one participant’s recorded trial order, with app, CLI and Python instructions."
hide:
  - navigation
  - toc
---

# Across the experiment

Mean total fixation duration per paragraph word across one participant’s
trials in the sample data. Each point is one trial. The sample data holds only part of the
session.

```python exec="true" html="true"
from gallery_examples import gallery_figure

print(gallery_figure("across-experiment"))
```

=== "In the app"

    1. Open your data in the :material/bar_chart: **Corpus Analysis** view and select **Participants**.
    2. Choose a participant and select **Open participant profile**. In **Chart settings**, set **View** to **Per-trial trend**.
    3. Choose a reading measure your data provides, and **Mean** in **Aggregate**. The horizontal axis is the trial order from the data’s `trial_index` or `TRIAL_INDEX` column. Without one, the app orders the trials by fixation time, or as listed.

    [Follow the progression tutorial](../tutorials/corpus-analysis/progression-over-time.md)

=== "CLI"

    Download the <a href="trend.parquet" download>trial means</a> and run
    this command in the download folder to redraw the chart above.

    ```bash
    scanpath-studio corpus --input trend.parquet --kind trend \
      --x-axis-title "Recorded trial order" \
      --measure-label "Mean total fixation duration per word (ms)" \
      --chart-title "Across the experiment · Participant A" \
      --width 1000 --height 450 --font-size 18 --font-family Arial -o trend.html
    ```

    For your own chart, open **Code for this chart** below the trend and
    choose **Download code and data (.zip)**.

=== "Python"

    The <a href="across-experiment.py" download>Python script</a> calculates
    the trial means from the sample data and draws the same chart.

    ```python exec="true"
    from gallery_examples import gallery_python

    print(gallery_python("across-experiment"))
    ```

[← All examples](../gallery.md)
