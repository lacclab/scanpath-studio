---
description: "Analyze an eye-tracking reading corpus: compare participants on one text, compare groups or conditions, and follow a reading measure over time."
---

# Analyze a corpus

<div class="grid cards" markdown>

- :material-text-box-search-outline:{ .lg .middle } **[Analyze one text](analyze-one-text.md)**

    Compare word-by-word measures across participants.

- :material-chart-box:{ .lg .middle } **[Compare groups or conditions](compare-groups.md)**

    Inspect group means and differences.

- :material-chart-timeline-variant:{ .lg .middle } **[Track changes over time](progression-over-time.md)**

    Inspect trends within or across trials.

</div>

## Before you start

Open **Sample data** to follow the examples, or use a dataset with
[reading measures in the Words table](../../guides/loading-data/index.md#reading-measures).
In **Corpus Analysis**, check the counts beside the dataset name. **Edit filters**
changes the trial selection here and in the Scanpath View. To compare readers
on one passage, map the same **Text ID** for each reading of it.

Choose **Texts** to compare passages or **Participants** to compare readers.
Under **Spread**, choose **Range**, **SD** or **None**. Select a dot to see its mean,
the chosen measure of spread and how many readings contributed.
**Open word profile** shows where in a text the values change.
**Open participant profile** compares one reader’s word values with the others.

## Keep the result

Open **Table and downloads** under a text or participant comparison. In a
detailed analysis that produces a table, use **Download results**. The CSV
saves the values. **Download recipe (JSON)** saves the dataset name, the trial filters, the analysis choices and the
counts. Keep the source data alongside the recipe so you can reproduce the result.

The text and participant summaries, **Text characteristics**, **Cohort
profile**, **Difference word profile** and **Overlaid word profiles** also have :material/grid_on: **Chart
layout** beside **Figure style**: the chart's height, font and text color, its
title and axis titles (a y title can sit above the plot), ticks, axis ranges
(on a word profile, the first and last word drawn), legend and dot sizes. Charts
are drawn in the app's own font, Source Sans (a saved file falls back to the
system's sans-serif where Source Sans is not installed), unless **Font** names
another; the stimulus font is kept for the plots that draw the text. Their
recipe keeps the chart as drawn, so the figure can be redrawn from the CSV and
recipe alone:

```bash
scanpath-studio corpus --input profiles.csv --recipe profiles.recipe.json -o profiles.pdf
```

To draw a summary with Python or the CLI, see
[Plot a summary in code](../../guides/corpus-workspace/index.md#plot-a-summary-in-code).
