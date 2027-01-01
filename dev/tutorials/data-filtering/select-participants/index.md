# Select participants by a field

Select participants using metadata such as native language, age or group.

Before you start, switch to **Full** at the top of the **Scanpath View** ([Essentials and Full](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/#essentials-and-full)).

1. Prepare one row per participant with an ID that matches the recordings. For an existing import, open **Data Management → Current dataset** → **Edit dataset**. Under **Data tables & column mapping**, attach the participant table. For a new import, use **Metadata** → **Participants**. Check the ID column and **Extra fields to keep**, then save the dataset.
1. Open the filter () beside **Select trial** and find **By participant**.
1. Choose a field and the values or range to keep. If someone is missing, check that their ID matches in both files, including any leading zeros.
1. Check the remaining participant IDs and [export the selection](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-filtering/#every-task-ends-the-same-way).

To also apply trial-level quality criteria, follow [Exclude unsuitable trials](https://lacclab.github.io/scanpath-studio/dev/tutorials/data-filtering/exclude-unsuitable-trials/index.md).
