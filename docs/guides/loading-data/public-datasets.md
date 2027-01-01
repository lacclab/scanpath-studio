---
title: "Public datasets"
description: "The public eye-tracking-while-reading corpora Scanpath Studio opens: language, readers, texts, download size, what each provides and its license."
---

# Public datasets

Scanpath Studio opens these public eye-tracking-while-reading corpora as
datasets. In the desktop app or a pip install, choose **+** →
:material/public: **Open a public dataset**, or open
:material/database: **Data Management** → **Dataset library**. Open a dataset to download its
files from the corpus host. If it says
**Needs setup**, follow its home page link to obtain the files. Choose
**Edit** on its library row and point **Data directory** at their folder.
**Select dataset** lists the dataset once the files are there. The online
demo doesn't download datasets.

```python exec="true"
from docs_support import public_datasets_table

print(public_datasets_table())
```

Readers and texts are the corpus' own counts. Size is the space the download
takes on disk. Screen gives the canvas used for figures. In MECO, recording
screens varied by lab.

If a corpus has several variants, such as one per reading regime, the Dataset
library groups them in one row. Choose a variant when you open the corpus.
Each one has its own entry in **Select dataset**.

More public datasets are being added.
[Suggest one](https://github.com/lacclab/scanpath-studio/issues/new?template=dataset_suggestion.md).

## In code

Each public dataset has a Python loader and a `scanpath-studio render`
flag. For downloadable datasets, pass `download=True` in Python or let
`render` fetch missing files. For datasets that need setup, pass the folder
containing the files you obtained. See [Load the sample data and public datasets](../../api.md#load-the-sample-data-and-public-datasets)
and the [`render` input options](../../cli.md#flags-input).

To add a public dataset to Scanpath Studio yourself, see
[Adding a public dataset](https://github.com/lacclab/scanpath-studio/blob/main/docs/contributing-a-dataset.md).
