# Exclude unsuitable trials

Apply your exclusion criteria and leave rejected trials out of the selection.

Before you start, switch to **Full** at the top of the **Scanpath View** ([Essentials and Full](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/#essentials-and-full)).

1. [Review the session](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-collection/check-a-session/#2-inspect-a-trial). Judge each trial against your study's criteria. A scanpath pattern alone does not establish skimming or poor calibration.
1. Open **Annotations**. If the trial has several screens, choose **Whole trial**. Add the tag `exclude` and write a short reason in **Notes**.
1. Open the filter () beside **Select trial**. Under **By trial annotation**, add `exclude` to **Excluding tags**.
1. [Check and export the selection](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-filtering/#every-task-ends-the-same-way).

To bring those trials back, remove `exclude` from **Excluding tags**. The tags and notes stay on the trials. If a trial still appears when you apply the filter, check whether you tagged only one screen.

\[!\[

\](../../../assets/workflows/favorites_poster.webp)\](../../../assets/workflows/favorites.mp4)

*The recording shows stars and tags. For the selection above, use the `exclude` tag and **Excluding tags**.*
