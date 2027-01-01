# Track changes over time

Inspect a measure within trials or across a session.

1. [Select the trials](https://lacclab.github.io/scanpath-studio/dev/tutorials/corpus-analysis/#before-you-start) and open **Corpus Analysis**.

1. To follow one reader, choose **Participants**, select a reader and open their profile. To follow a group, choose **Groups** and turn off **Compare two groups**. In **Chart settings**, choose the **View** you need.

   | Scope                                                       | View                            |
   | ----------------------------------------------------------- | ------------------------------- |
   | One participant across trials                               | **Per-trial trend**             |
   | Fixation duration within trials, pooled for one participant | **Fixation duration over time** |
   | A group across trials                                       | **Group trend**                 |

1. Choose a measure and, where available, an **Aggregate**. For a trend across trials, check that `trial_index` or `TRIAL_INDEX` records the order each participant saw them. Without it, the app uses fixation times or the order in the table. Check that order against your experiment log before interpreting the trend. For changes within a trial, set **X axis** to **Fixation order** or, if fixation onsets are available, **Time (ms)**.

1. To redraw the trend in Python or from the command line, open [**Code for this chart**](https://lacclab.github.io/scanpath-studio/dev/guides/corpus-workspace/#redraw-a-chart-in-code) and download the ZIP. For a group trend, turn on **Show each participant** in **Chart settings** before downloading to include the individual lines. You can also [download the results table and recipe](https://lacclab.github.io/scanpath-studio/dev/tutorials/corpus-analysis/#keep-the-result).
