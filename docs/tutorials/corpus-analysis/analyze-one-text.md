---
description: "Compare how participants read the words of one text using the reading measures in your data."
---

# Analyze one text

1. [Select the trials](index.md#before-you-start), then open
   :material/bar_chart: **Corpus Analysis** and choose a **Reading measure**.
   In the sample data, try **Total fixation duration — TFD**.
2. In **Texts**, select a dot or use **Find a text**, then choose **Open
   word profile**. The **Cohort profile** shows a point for each word with
   enough observations. Hover over a point to read the word and its value.
3. Open **Readings behind a word** to check which participants supplied a
   value. A blank cell means that reading had no recorded value for the
   selected measure. Choose **Open** in that row to see the word highlighted
   on the participant’s scanpath. Return to **Corpus Analysis** to continue.
   In **Chart settings**, **Aggregate** sets how the
   profile combines values, **Spread** controls the shaded band, and **Min
   participants per word** sets how many readers must contribute.
4. In **Chart settings**, use **View** to explore the same text. **Measure on the stimulus** colors
   the words in their original positions. **Measure vs feature** compares the
   reading measure with a feature in the Words table, such as surprisal,
   with r and n in the plot. **Word length (letters)** is counted from the
   words themselves: letters only, without punctuation or digits. Its **Chart layout** sets the titles, axes,
   dots and trend line, and its recipe redraws the chart.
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
