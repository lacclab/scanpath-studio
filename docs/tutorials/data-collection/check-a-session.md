---
description: "Inspect an eye-tracking recording trial by trial — fixations against raw gaze and word boxes — tag the trials that need attention, and save the review."
---

# Check a session

Inspect a recording and save the trials that need attention.

Before you start, switch to **Full** at the top of the :material/route:
**Scanpath View** ([Essentials and Full](../../guides/scanpath-visualization/index.md#essentials-and-full)).

## 1. Open the session { #1-load-the-session }

[Import your tables](../../guides/loading-data/index.md#add-your-own-data), or
select a loaded dataset. Check that its **Recording setup** matches the screen
used in the experiment.

## 2. Inspect a trial

In the :material/route: **Scanpath View**, choose a reading in **Select trial**.
For a trial with several screens, choose the passage in **Screen**. Select
**Scanpath** under **Presets** to see all fixations at once. In **Layers**,
turn on :material/crop_square: **Word boxes**.

- Compare the word boxes with the stimulus image, if available.
- Check where the fixations fall relative to the words.
- Look for gaps, shifts or off-screen positions. If you have gaze samples,
  turn on **Raw gaze** to compare the samples with the fixation markers.

For a consistent offset, check [coordinate units and screen setup](../../faq.md#the-fixations-dont-line-up-with-the-text).

## 3. Replay the recording { #3-replay-the-recording }

Choose :material/movie: **Replay** to follow the fixation order and timing.
To mark short or long fixations, or fixations outside the text, open
:material/filter_list: **Filters & highlights** ▾ → **Fixations** and set
**Short**, **Long** or **Outside the text** to **Highlight**. A gap or an
unusual scanpath does not tell you its cause.

<video class="sps-shot" controls muted loop playsinline preload="none"
       poster="../../../assets/workflows/replay_poster.webp" data-autoplay
       aria-label="Replaying a reading, sped up to four times real time">
  <source src="../../../assets/workflows/replay.mp4" type="video/mp4">
</video>

## 4. Record the review

In :material/edit_note: **Annotations**, choose **Whole trial** if the trial
has several screens. Add the tag `review` and describe the observation in
**Notes**. Choose **This screen** for a separate screen-specific note.
Use ◀ ▶ beside **Select trial** to move to the next reading.

## 5. Save the review { #5-save-the-review }

Export stars, tags and notes from :material/database: **Data Management**
→ **Current dataset → Annotations → Export**. The file includes participant and trial IDs.
**Open** on an annotation row returns to that trial.

Choose **Import** to compare a second reviewer’s file with your annotations.
The preview counts new, identical and differing entries. Use **Open disputed
reading** to inspect both entries alongside the scanpath, or **Download
disagreements** to discuss them later.

**Apply import** adds new entries and keeps yours where the two differ.
Choose **Replace differing annotations with the file's entries** only if you
want to replace each entire disputed entry. **Cancel import** leaves your
annotations unchanged.

For exclusion decisions, follow [Exclude unsuitable trials](../data-filtering/exclude-unsuitable-trials.md).
