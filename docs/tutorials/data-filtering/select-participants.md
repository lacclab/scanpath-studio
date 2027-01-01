---
description: "Select eye-tracking participants by metadata such as native language, age or group, by attaching a participant metadata table to the dataset."
---

# Select participants by a field

Select participants using metadata such as native language, age or group.

Before you start, switch to **Full** at the top of the :material/route:
**Scanpath View** ([Essentials and Full](../../guides/scanpath-visualization/index.md#essentials-and-full)).

1. Prepare one row per participant with an ID that matches the recordings.
   For an existing import, open :material/database: **Data Management → Current
   dataset** → :material/edit: **Edit dataset**. Under **Data tables & column
   mapping**, attach the participant table. For a new import, use **Metadata**
   → **Participants**. Check the ID column and **Extra fields to keep**, then
   save the dataset.
2. Open the filter (:material/filter_alt:) beside **Select trial** and find
   **By participant**.
3. Choose a field and the values or range to keep. If someone is missing,
   check that their ID matches in both files, including any leading zeros.
4. Check the remaining participant IDs and
   [export the selection](index.md#every-task-ends-the-same-way).

To also apply trial-level quality criteria, follow
[Exclude unsuitable trials](exclude-unsuitable-trials.md).
