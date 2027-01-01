---
description: "Summarize eye-tracking reading measures by text, participant or group, plot them against word features such as surprisal, and compare groups."
---

# Corpus Analysis

Open :material/bar_chart: **Corpus Analysis** and check the trial and
participant counts beside the dataset picker. This page uses the same trial
filters as the Scanpath View. Choose **Edit filters** to change the selection
or **Clear** to remove active filters in both views.

With recorded durations and no mapped word measures, **Participant fixation
charts** opens first. Choose a reader for **Fixation duration over time**.
**Saccade vs fixation duration** also needs an incoming saccade amplitude
on at least one fixation with a duration.

<figure class="sps-screenshot" markdown>
![Total fixation duration across 12 texts, ranked by mean with a line showing the participant range](../../assets/screenshots/corpus-analysis.webp)
</figure>

## Compare the corpus

Choose **Texts** to compare passages or **Participants** to compare readers.
The chart opens with a reading measure from your Words table. Use **Reading
measure** to change it.

| Destination | Dot | Line with **Spread** set to **Range** (default) |
| --- | --- | --- |
| **Texts** | Mean across participants who read the text | Lowest to highest participant mean |
| **Participants** | Mean across that participant’s readings | Lowest to highest reading mean |

Each reading contributes the mean of its finite word values across all its
screens. When a participant reads a text more than once, their reading means
are averaged before they contribute to the text mean.

Means include recorded zeros and omit blank or infinite values. For example,
a word the reader never fixated can have a blank first fixation duration
and a total fixation duration of zero. The zero counts toward mean total fixation duration.
The blank contributes nothing to mean first fixation duration.

Choose **SD** under **Spread** to draw the mean ± one sample standard
deviation. For **Texts**, the SD is across participant means. For
**Participants**, it is across reading means. With only one contributing
mean, the dot appears alone and the CSV leaves `sd` blank. Choose **None** to
draw the means alone, without lines.

The chart starts with the 12 highest means. Select a dot to see the exact mean,
range or SD, and number of observations. Use **Find a text** or **Find a participant**
to inspect any ID, including one outside the first 12. To see the whole corpus
at once, set **Show** to **All texts** or **All participants**. Every one then has
its own place along the x axis, from the lowest mean to the highest, with the
same means and lines. Up to 30 are named under the axis. With more, hover over a
dot to read its name. **Table and downloads**
includes every group with the required IDs, even those with no recorded values.
Rates appear as percentages on screen and as proportions from 0 to 1 in the CSV.

Text summaries use the Text ID mapped in the Words table. Without one,
**Participants** opens first and **Texts** lets you inspect a single reading.
A saved dataset without this mapping information uses its stored text IDs.
Shared word boxes can carry a value for the stimulus. It can tint the word
but contributes no participant measurements. A measure calculated separately
for each reading still counts.

## Compare the texts themselves

Beside **Texts**, choose **Text characteristics** to compare the texts in your
selection by their own properties instead of how they were read. **Text
characteristic** picks the number of words, or the mean of a word feature in
your data over each text's words, such as word length or word frequency. Words
without a value are left out of the mean. For texts with several screens,
**Screen** keeps one of them, such as the passage without its question.

**Show** works as it does for the reading measures. **Table and downloads** holds every characteristic of every text, and a recipe
that redraws the chart. **Back to reading measures** returns to the comparison
of reading measures.

## Choose a view

Beside **Texts**, choose **Open word profile** to see where in a passage the
measure changes. Beside **Participants**, **Open participant profile** compares
one reader’s word values with the rest of the selected participants.
If you selected a dot or used the search box, the profile opens for that text
or participant. It uses the measure shown in the summary. Use **Back to texts** or
**Back to participants** to return to the comparison.

The text mean covers all screens of each reading. For a text with several
screens, select the dot and choose **Screen for word profile** before opening
the profile. The profile describes just that screen, so its mean may differ
from the dot.

In a participant profile, the wider parts of a violin show where more duration
observations fall. A skip or regression rate has a percentage and the word
counts behind it. Each measured word counts equally here, so longer readings
can carry more weight than in the participant summary.

Open **Chart settings** to change the **View**. **Fixation duration over time**
draws a band of ±1 SEM, unless **Spread** is **None**. In a word profile,
**Aggregate** sets how values are combined, **Spread** controls the shaded band
(**None** leaves it out, and its columns out of the CSV),
and **Min participants per word** sets how many readers must contribute.
Hover over a word to see the reader count. With one reader, the value stays
visible at the default threshold and the spread columns are blank in the CSV.
When several readers give identical values, the band has zero width.

The **Word × participant heatmap** and **Two-group word heatmap** keep a
column for every word on the selected screen and word version. Missing
values appear gray in the chart and blank in the download. Zero has its
own color on the scale.

**Readings behind a word** shows the source measurements and the value each
participant contributes after combining repeated readings. A blank or infinite
measurement contributes no value. The profile leaves a gap at a word below
the participant threshold. Choose **Open** in a row to see that participant’s
trial and screen in **Scanpath View**. The static plot highlights the word,
and the **AOIs** table selects its row, even when the reader skipped it.

Each distinct set of word IDs and spellings on a screen counts as a
separate **Word version**, including a reading that omits a word. For
example, if one reader’s Words table lists two words and another’s lists
the same two plus a third, the profiles keep those readings separate.
A missing reading measure alone does not change the version.

Corpus Analysis starts with the version that has the most readings in
the current selection. Choose a version to keep its exact set of words
in the saved recipe. **Measure on the stimulus** lets you choose among
different layouts of the same words.

### Compare words by a feature { #measure-vs-feature }

**Measure vs feature** plots each word's value against a property of the word,
such as its length or frequency. Set **Words of** to **All texts** to put the
words of every text in your selection on one chart. Each dot is still one word
in one text, averaged across its participants. For texts with several screens,
**Screen** keeps one of them. Where readers of a text saw different words, the
chart uses the version most of them saw, and the line above it says how many
readings that leaves out.

In **Chart settings**, **Line** draws a straight trend with Pearson r, or the
mean of the words along the feature: at each whole number of a feature such as
word length, else in equal steps. A step with very few words has no mean.
**Spread dots sideways** moves the dots of a whole-number feature up to 0.3 to
either side, so that they hide each other less. The line, the hover labels and
the CSV keep the recorded values. With more than 5,000 words, an SVG or PDF
export holds the dots and the line as an image, and the axes as vectors.

## Include reading measures in your Words table { #supply-reading-measures }

Word summaries need at least one [reading measure in your Words table](../loading-data/index.md#reading-measures),
such as first fixation duration or total fixation duration. If prompted,
choose **Map reading measures** to identify those columns in an editable
dataset, or **Add a Words table** if you imported only fixations or samples.
Participant fixation charts need only the Fixations table.

## Compare groups

Choose **Groups** to see the two group means and their difference, with the
same dot-and-range chart as Texts and Participants, one row per group. In
**Chart settings**, set **Chart** to **Bars** for one bar per group, with the
standard error of the mean (SEM) or the SD across participants as **Error
bars**, or **None** for the bars alone. Without participant IDs the SEM is not
offered. Open
**Edit groups** to change which readings belong to A and B. **Split a field**
uses the values of a column. **Independent filter sets** lets you choose
participants, texts or conditions separately for each group. To examine the
first group on its own, turn off **Compare two groups**. Its **Group trend**
view draws a band of ±1 SEM around the line, unless **Spread** in **Chart
settings** is **None**.
For skip and regression rates, **Group means & difference** shows each mean
as a percentage and their difference in percentage points. A word-by-word
comparison across readings needs a shared Text ID in the Words table.

### Compare datasets

To compare two studies, open **Groups → Edit groups → Compare with datasets**
and add the second dataset. The app splits the readings by **Dataset**.
Group A starts with the current dataset and Group B with the one you added.
Choose **Independent filter sets** to narrow either group by participant,
text or condition. The added dataset affects only **Groups**.

Use **Edit filters** for the current dataset. For an added dataset, open
its **Filter** section and choose participants, texts or trial fields.
For a numeric field, select a range. Check the count below the controls
to see how many readings remain. The recipe saves each dataset’s filters
and reapplies them when you rerun the analysis.

The measure picker lists only measures available in every selected dataset.
Word comparisons also need a shared **Text ID**. Readers with the same ID
in two studies stay separate. The app labels readers from an added dataset
as *dataset · participant*.

Download a public corpus or the sample data before adding it to a comparison
on your computer. To reproduce the comparison, [save the recipe](#save-results).
A share link omits the group definitions and the added datasets.

For a repeated-measures design, **Within-participant contrast** shows each
participant's mean in A and B and the difference A − B. The summary averages
only complete pairs. The CSV keeps readers who are missing either condition.

In **Edit filters**, **Study inclusion and exclusions** downloads participant and reading counts
for the active pool. The separate per-reading file names all matching
exclusion reasons, so a reading that fails two rules counts only once.

## Redraw a chart in code

Open **Code for this chart** below a chart. Select **Python** or **CLI** to
see the code for the current view. For example, a **Per-trial trend** retains
the trial order, gaps left by filters and any individual participant lines
shown on a group trend.

1. Choose **Download code and data (.zip)** and unzip it. The folder contains
   two scripts and the chart's input table in Parquet format.
2. In that folder, with Scanpath Studio installed, run `python` followed by
   the `.py` filename or `sh` followed by the `.sh` filename. Either writes
   an interactive HTML figure. If you copy the code, **Data only (.parquet)**
   downloads the same input table separately.
3. To adapt the figure, edit the settings in the script. Change the output
   extension to `.svg`, `.pdf` or `.png` for a static figure.

The scripts plot the saved values. The table preserves identifiers such as
`001`, missing values and the rows needed to draw the chart. It may include
participant IDs and stimulus text. Check the files before sharing them.
To recalculate measures for a different selection of trials, use the original
data and the analysis recipe where available.

## Save results

In **Texts** or **Participants**, open **Table and downloads** below the comparison.
Detailed analyses that produce a table have a **Download results** menu.
The CSV saves the values.
**Download recipe (JSON)** records the dataset, trial filters, analysis choices
and counts. Keep the source files with the recipe to rerun the analysis.

A cohort profile's **Methods draft** records its measure, grouping,
normalization, spread, reader threshold, trial filters and software version.
**Compare profile revisions** saves a separate snapshot with individual reader
IDs and measurements. After correcting a source file, open an earlier
snapshot there to see which readings or word values changed.
Each finite observation, including a repeated row, contributes to the
reader’s value for that word. Each reader contributes once to the profile.

### Rerun an overview or word profile { #rerun-a-cohort-or-group-difference-profile }

Use `scanpath-studio recipe` with the source data and the downloaded JSON
recipe to regenerate a text or participant summary, **Text characteristics**,
**Cohort profile**, **Measure vs feature**, **Difference word profile** or
**Overlaid word profiles**. Add `--figure profile.pdf` to recreate the chart
with its saved **Chart layout**. If you already have the CSV and only need
the chart, use [`scanpath-studio corpus`](../../cli.md#corpus).
New recipes record column mappings, columns derived from file names and
character-box merges. A group comparison also records the names and filters
for each group and the order of subtraction for a difference.

```bash
scanpath-studio recipe profile.recipe.json --words words.csv --fixations fixations.csv -o profile.csv
```

For the sample data, use `--sample` in place of the table paths. A profile of
two datasets needs the other one too: `--compare-words` and
`--compare-fixations`, or `--compare-sample`. Its recipe records that dataset's name and column mapping. If you
filtered by participant, trial or text metadata, supply the original table with
`--participant-metadata`, `--trial-metadata` or `--text-metadata`. For a star
or tag filter, supply the dataset’s exported annotations with `--annotations`.
A recipe also records a checksum of the CSV. If the rows or values differ,
the command reports the mismatch before writing the output. A recipe
without a checksum skips this check. Supply its original mappings if needed, and download a
fresh recipe when one of its filter labels is ambiguous. In Python, pass
the decoded recipe or its path and the normalized frames to
[`run_analysis_recipe`][scanpath_studio.api.run_analysis_recipe] (with
`compared_datasets=` for the other datasets), and the
recipe and its table to
[`plot_analysis_recipe`][scanpath_studio.api.plot_analysis_recipe] for the
figure.

## Plot a summary in code

Start from a tidy summary table, such as a **Cohort profile** table downloaded
from Corpus Analysis. A word profile needs `word_id` and `value` columns, with
optional `lo` and `hi` for a band. The downloaded table names the word ID column
as your data does, so rename it to `word_id` if needed.
For a text or participant summary CSV of skip or regression rates, use `kind="overview"` with
`as_percent=True` in Python, or `--kind overview --percent` with the CLI.
Set `series_col` or `--series-col` to the CSV’s text or participant ID column.
For a summary with an `sd` column, set `overview_spread="sd"` in Python or
add `--overview-spread sd` on the command line. For the means alone, or for one
value per text, such as its number of words, set it to `none`. `kind="ranked"` draws the same CSV with
every text or participant side by side. For group means with error bars, use
`kind="means"` and a column named `error`.
For a trend over trial order, see [Across the experiment](../../gallery/across-experiment.md).

??? example "Python and CLI: word profile"

    === "Python"

        ```python
        import pandas as pd
        import scanpath_studio as sps

        profile = pd.read_csv("profile.csv")
        fig = sps.plot_corpus_figure(
            profile, kind="profile", measure_label="Total fixation duration (ms)"
        )
        sps.save_figure(fig, "profile.html")
        ```

    === "CLI"

        ```bash
        scanpath-studio corpus --input profile.csv --kind profile \
          --measure-label "Total fixation duration (ms)" -o profile.html
        ```

    [API parameters](../../api.md#scanpath_studio.api.plot_corpus_figure) ·
    [CLI options](../../cli.md#corpus)
