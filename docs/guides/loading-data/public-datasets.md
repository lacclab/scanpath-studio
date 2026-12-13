---
title: "Public datasets"
description: "The public eye-tracking-while-reading corpora Scanpath Studio opens: language, readers, texts, download size, what each provides and its license."
---

# Public datasets

Scanpath Studio opens these public eye-tracking-while-reading corpora as
datasets. In the desktop app or a pip install, choose **+** →
:material/public: **Open a public dataset**, or open
:material/database: **Data Management** → **Dataset library**. A dataset
downloads from its own host the first time you open it and stays on your
computer. **Select dataset** lists it once its files are there. The online
demo doesn't download datasets.

```python exec="true"
from docs_support import public_datasets_table

print(public_datasets_table())
```

Readers and texts are the corpus' own counts. Size is the space the files take
on disk once downloaded, and Screen the resolution the text was shown at, which
the dataset's figures are drawn to scale on. A corpus published as one dataset per variant, such as
one per reading regime, is one row of the Dataset library: opening it asks
which variant to open, and each variant you download is its own entry in
**Select dataset**.

More public datasets are being added.
[Suggest one](https://github.com/lacclab/scanpath-studio/issues/new?template=dataset_suggestion.md).

## In code

Each public dataset has a loader in the Python API and a flag on
`scanpath-studio render`, which download the files on first use as the app
does. See [Load the bundled demo and public datasets](../../api.md#load-the-bundled-demo-and-public-datasets)
and the [`render` input options](../../cli.md#flags-input).

To add a public dataset to Scanpath Studio yourself, see
[Adding a public dataset](https://github.com/lacclab/scanpath-studio/blob/main/docs/contributing-a-dataset.md).
