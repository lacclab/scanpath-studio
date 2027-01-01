---
title: "Public datasets"
description: "The public eye-tracking-while-reading corpora Scanpath Studio opens: language, readers, texts, disk space, what each provides and its license."
---

# Public datasets

In the desktop app or a local Python installation, choose **+** →
:material/public: **Open a public dataset**, or go to
:material/database: **Data Management** → **Dataset library**.
Open a corpus to download its files. For **Needs setup**, get the files
from the linked home page, then choose **Edit** and set **Data directory**
to their folder. The online demo lists the datasets but cannot download them.

```python exec="true"
from docs_support import public_datasets_table

print(public_datasets_table())
```

**Size** is the space the files take on disk. **Screen** is the default
canvas size. MECO uses 1920 × 1080 px because recording screens varied
by lab. Its reports include fixation coordinates but no word positions,
so the plots show fixations without text.

For a corpus with several variants, open its entry in **Dataset library**
and choose a wave or reading regime. Each downloaded variant appears
separately in **Select dataset**.

[Suggest a public dataset](https://github.com/lacclab/scanpath-studio/issues/new?template=dataset_suggestion.md).

## In code

For downloadable corpora, `scanpath-studio render` fetches missing files.
In Python, pass `download=True` to the loader. For **Needs setup**, supply
the folder containing the files you obtained. See
[Load the sample data and public datasets](../../api.md#load-the-sample-data-and-public-datasets)
and the [`render` input options](../../cli.md#flags-input).

To add a public dataset to Scanpath Studio yourself, see
[Adding a public dataset](https://github.com/lacclab/scanpath-studio/blob/main/docs/contributing-a-dataset.md).
