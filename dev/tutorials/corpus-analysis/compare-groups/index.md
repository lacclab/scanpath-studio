# Compare groups or conditions

To compare two reading conditions in the sample data, use the advanced (**Adv**) and elementary (**Ele**) versions of its texts.

1. [Select the trials](https://lacclab.github.io/scanpath-studio/dev/tutorials/corpus-analysis/#before-you-start), keeping both **Adv** and **Ele**. Open **Corpus Analysis** → **Groups** and choose **Total fixation duration — TFD**. If needed, turn on **Compare two groups** and select **Group means & difference** in **Chart settings**.
1. Open **Edit groups**. Choose **Split a field** and select `difficulty_level`. Assign **Adv** to Group A and **Ele** to Group B. Each group needs at least one value. If either condition is missing, check **Edit filters**. Use **Group A name** and **Group B name** to label the charts, tables and recipes. To set separate criteria for each group, choose **Independent filter sets**. A group with no filters includes all selected trials.
1. Read **Difference (A − B)**. For total fixation duration, a difference of 20 ms means that Group A spent 20 ms longer per word on average. The counts show how many participants contributed a value to each mean. For a rate, a change from 30% in B to 40% in A is a difference of 10 percentage points.
1. [Download the table and recipe](https://lacclab.github.io/scanpath-studio/dev/tutorials/corpus-analysis/#keep-the-result).

To compare two datasets instead, such as two studies' cohorts, add the other dataset under **Compare with datasets** in **Edit groups**. The groups then split by **Dataset**: this dataset is Group A and the added one Group B. See [Compare datasets](https://lacclab.github.io/scanpath-studio/dev/guides/corpus-workspace/#compare-datasets).

For a different comparison, open **Chart settings** and choose a **View**. To explore Group A on its own, turn off **Compare two groups**.

The word views (**Difference word profile**, **Overlaid word profiles** and **Two-group word heatmap**) compare both groups on the same words. **Overlaid word profiles** draws each group's line along the text with its spread band. If the word IDs or spellings differ across readings, even by one missing word, choose a **Word version** for both groups as in [Analyze one text](https://lacclab.github.io/scanpath-studio/dev/tutorials/corpus-analysis/analyze-one-text/index.md).

For each participant, **Group means & difference** averages the words with a recorded value across all their selected trials. A trial with more measured words has more weight in that participant's mean. The group mean then gives each participant equal weight. In **Participants**, each reading contributes one mean to the summary, so the two views can give different values.

A participant who read both conditions contributes to both group means. Choose **Within-participant contrast** to compare only participants with values in both conditions. **Standardized difference** (Cohen’s *d*) requires separate groups with at least two participants each and a nonzero pooled standard deviation.
