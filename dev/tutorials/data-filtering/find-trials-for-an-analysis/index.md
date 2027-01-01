# Find trials with specific fixation patterns

Highlight fixations to spot a pattern, then tag the trials you want to include. Highlighting alone leaves the trial list unchanged.

Before you start, switch to **Full** at the top of the **Scanpath View** ([Essentials and Full](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/#essentials-and-full)).

1. Open **Filters & highlights** ▾ → **Fixations**.

1. In the **Action** column, choose **Highlight** for the rule you need.

   - **Short** or **Long**, with a duration threshold in **ms**
   - **Outside the text**, for fixations in no word box
   - **Near a blink**, if your data has a blink column

1. Step through the trials. In **Annotations**, choose **Whole trial** when the scope is available. Tag qualifying trials `include`.

1. Open the filter () beside **Select trial**. Under **By trial annotation**, add `include` to **With any of these tags**.

1. [Check and export the selection](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-filtering/#every-task-ends-the-same-way).
