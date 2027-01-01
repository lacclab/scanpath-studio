# Filter data

- **[Exclude unsuitable trials](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-filtering/exclude-unsuitable-trials/index.md)**

  Leave tagged trials out.

- **[Select participants by a field](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-filtering/select-participants/index.md)**

  Use participant metadata.

- **[Find trials with specific fixation patterns](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-filtering/find-trials-for-an-analysis/index.md)**

  Select trials after inspecting fixations.

## Before you start

Open a dataset in the **Scanpath View**. The filter () beside **Select trial** selects whole trials. **Filters & highlights** in the Plot controls changes which fixations and saccades the figure draws. Switch to **Full** at the top of the Scanpath View to use trial filters, fixation highlights, and batch export ([Essentials and Full](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/#essentials-and-full)).

\[!\[

\](../../assets/workflows/trial-filtering_poster.webp)\](../../assets/workflows/trial-filtering.mp4)

## Check and export the selection

1. Read **Filtered** under **Select trial** to check how many trials remain. If the list is empty, reopen and remove a restriction or choose **✕ Clear all filters**. Check the participant count in **Data Management → Current dataset → Overview** and inspect a few readings.
1. Follow [Export every trial](https://lacclab.github.io/scanpath-studio/dev/tutorials/exporting-figures/export-every-trial/index.md) and choose **All filtered trials**. The bundle's `index.csv` lists its files with their participant and trial IDs.
1. To save the full review, open [Data Management → Current dataset → Annotations → Export](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-collection/check-a-session/#5-save-the-review) and choose **All annotations (JSON)**. This keeps the reasons for excluding trials. An export bundle includes annotations only for the trials it contains.
