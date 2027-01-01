---
description: "Compare how participants read the words of one text using the reading measures in your data."
---

# Analyze one text

1. [Select the trials](index.md#before-you-start), then open
   :material/bar_chart: **Corpus Analysis** and choose a **Reading measure**.
   In the sample data, try **Total fixation duration — TFD**.
2. In **Texts**, select a dot or use **Find a text**. If **Screen for word
   profile** appears, choose **Paragraph** for the sample data. Click **Open
   word profile**. The summary covers all screens. The **Cohort profile** shows
   the selected screen. Hover over a point to see the word and its value.
3. In **Readings behind a word**, blank cells indicate missing values.
   Choose **Open** in a row to see the word highlighted on that reader’s
   scanpath. If the profile has a gap, compare the number of readers with
   values to **Min participants per word** in **Chart settings**.
   **Aggregate** combines values and **Spread** controls the shaded band.
4. In **Chart settings → View**, choose **Measure on the stimulus** to see
   values at the words’ original positions. **Measure vs feature** plots
   values against surprisal or **Word length (letters)**, which excludes
   digits and punctuation. With at least two distinct numeric feature values,
   **Line → Straight trend** shows Pearson’s *r* and the observation count (*n*).
   Use **Chart layout** to adjust titles, axes, dots and the line.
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
