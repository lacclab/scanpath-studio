# Check a session

Inspect a recording and save the trials that need attention.

Before you start, switch to **Full** at the top of the **Scanpath View** ([Essentials and Full](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/#essentials-and-full)).

## 1. Open the session

[Import your tables](https://lacclab.github.io/scanpath-studio/dev/guides/loading-data/#add-your-own-data), or select a loaded dataset. Check that its **Recording setup** matches the screen used in the experiment.

## 2. Inspect a trial

In the **Scanpath View**, choose a reading in **Select trial**. For a trial with several screens, choose the passage in **Screen**. Select **Scanpath** under **Presets** to see all fixations at once. In **Layers**, turn on **Word boxes**.

- Compare the word boxes with the stimulus image, if available.
- Check where the fixations fall relative to the words.
- Look for gaps, shifts or off-screen positions. If you have gaze samples, turn on **Raw gaze** to compare the samples with the fixation markers.

For a consistent offset, check [coordinate units and screen setup](https://lacclab.github.io/scanpath-studio/dev/faq/#the-fixations-dont-line-up-with-the-text).

## 3. Replay the recording

Choose **Replay** to follow the fixation order and timing. To mark short or long fixations, or fixations outside the text, open **Filters & highlights** ▾ → **Fixations** and set **Short**, **Long** or **Outside the text** to **Highlight**. A gap or an unusual scanpath does not tell you its cause.

\[!\[

\](../../../assets/workflows/replay_poster.webp)\](../../../assets/workflows/replay.mp4)

## 4. Record the review

In **Annotations**, choose **Whole trial** if the trial has several screens. Add the tag `review` and describe the observation in **Notes**. Choose **This screen** for a separate screen-specific note. Use ◀ ▶ beside **Select trial** to move to the next reading.

## 5. Save the review

Export stars, tags and notes from **Data Management** → **Current dataset → Annotations → Export**. The file includes participant and trial IDs. **Open** on an annotation row returns to that trial.

Choose **Import** to compare a second reviewer’s file with your annotations. The preview counts new, identical and differing entries. Use **Open disputed reading** to inspect both entries alongside the scanpath, or **Download disagreements** to discuss them later.

**Apply import** adds new entries and keeps yours where the two differ. Choose **Replace differing annotations with the file's entries** only if you want to replace each entire disputed entry. **Cancel import** leaves your annotations unchanged.

For exclusion decisions, follow [Exclude unsuitable trials](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-filtering/exclude-unsuitable-trials/index.md).
