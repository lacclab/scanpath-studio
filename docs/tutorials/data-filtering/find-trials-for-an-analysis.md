---
description: "Find eye-tracking trials with particular fixation patterns — short or long fixations, fixations outside the text, or blinks — and tag them for an analysis."
---

# Find trials with specific fixation patterns { #find-the-trials-an-analysis-needs }

Highlight fixations to spot a pattern, then tag the trials you want to
include. Highlighting alone leaves the trial list unchanged.

Before you start, switch to **Full** at the top of the :material/route:
**Scanpath View** ([Essentials and Full](../../guides/scanpath-visualization/index.md#essentials-and-full)).

1. Open :material/filter_list: **Filters & highlights** ▾ → **Fixations**.
2. In the **Action** column, choose **Highlight** for the rule you need.

    - **Short** or **Long**, with a duration threshold in **ms**
    - **Outside the text**, for fixations in no word box
    - **Near a blink**, if your data has a blink column

3. Step through the trials. In :material/edit_note: **Annotations**, choose
   **Whole trial** when the scope is available. Tag qualifying trials
   `include`.
4. Open the filter (:material/filter_alt:) beside **Select trial**. Under
   **By trial annotation**, add `include` to **With any of these tags**.
5. [Check and export the selection](index.md#every-task-ends-the-same-way).
