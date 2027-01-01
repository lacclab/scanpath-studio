---
description: "Compare how participants read the words of one text using the reading measures in your data."
---

# Analyze one text

1. [Select the trials](index.md#before-you-start), then open
   :material/bar_chart: **Corpus Analysis** and choose a **Reading measure**.
   In the sample data, try **Total fixation duration — TFD**.
2. In **Texts**, select a dot or use **Find a text**. If **Screen for word
   profile** appears, choose **Paragraph** for the sample data. Click **Open
   word profile**. The summary covers all screens, while the **Cohort profile**
   shows the selected screen. Hover over a point to read the word and its value.
3. If a word has no point, open **Readings behind a word**. Blank cells
   indicate missing values for this measure. Compare the number of readers who
   have a value with **Min participants per word** in **Chart settings**.
   **Aggregate** determines how the profile combines values and **Spread**
   controls the shaded band.
4. In **Chart settings → View**, choose **Measure on the stimulus** to see
   word values in their original positions. Choose **Measure vs feature**
   to plot the values against surprisal or **Word length (letters)**. Length
   counts letters and excludes punctuation and digits. For a numeric feature,
   choose **Line → Straight trend** to see Pearson’s *r* and the number of
   observations (*n*). The trend requires at least two observations with
   different feature values. Use **Chart layout** to adjust the titles,
   axes, dots and line. The recipe saves these choices.
5. [Download the table and recipe](index.md#keep-the-result).

If participants’ word tables differ, the **Word version** menu lets you
choose which readings to combine. Each distinct set of word IDs and
spellings is a separate version. For example, a reader whose table omits
the final word has a different version from readers whose tables include
it. The initial choice is the version with the most readings.

If your data has no mapped **Text ID**, open **Texts** to inspect a
single reading by its trial ID. To compare several readings, map the Words
column that identifies the same passage across participants. If the page
asks for reading measures, **Map reading measures** opens the column
mapping for an editable dataset. For an upload that contains only fixations
or gaze samples, **Add a Words table** opens the editor where you can attach
the report.

<video class="sps-shot" controls muted loop playsinline preload="none"
       poster="../../../assets/workflows/corpus-analysis_poster.webp" data-autoplay
       aria-label="Corpus Analysis: a measure on the stimulus, against surprisal, and between two groups">
  <source src="../../../assets/workflows/corpus-analysis.mp4" type="video/mp4">
</video>

*The recording shows total fixation duration on a text, against GPT-2 surprisal,
and between two groups.*
