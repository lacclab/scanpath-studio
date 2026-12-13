# Public datasets

Scanpath Studio opens these public eye-tracking-while-reading corpora as datasets. In the desktop app or a pip install, choose **+** → **Open a public dataset**, or open **Data Management** → **Dataset library**. A dataset downloads from its own host the first time you open it and stays on your computer. **Select dataset** lists it once its files are there. The online demo doesn't download datasets.

| Dataset                             | Language     | Readers | Texts | Size   | Screen         | What it provides                                                                                                                                                                                                                   | License                         | Home page                                                                                    |
| ----------------------------------- | ------------ | ------- | ----- | ------ | -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------- | -------------------------------------------------------------------------------------------- |
| **PoTeC — Potsdam Textbook Corpus** | German       | 75      | 12    | ~45 MB | 1680 × 1050 px | Fixations and word boxes. Fixation positions are reconstructed from the character each fixation landed on.                                                                                                                         | Not stated; see its home page   | [github.com/DiLi-Lab/PoTeC](https://github.com/DiLi-Lab/PoTeC)                               |
| **OneStop Eye Movements**           | English (L1) | 360     | 330   | 1.4 GB | 2560 × 1440 px | Fixations, word boxes, per-word reading measures and linguistic annotations, for every screen of a trial. One dataset per reading regime: Ordinary reading, Information seeking, Repeated reading, Information seeking (repeated). | CC BY 4.0 (texts: CC BY-SA 4.0) | [github.com/lacclab/OneStop-Eye-Movements](https://github.com/lacclab/OneStop-Eye-Movements) |

Readers and texts are the corpus' own counts. Size is the space the files take on disk once downloaded, and Screen the resolution the text was shown at, which the dataset's figures are drawn to scale on. A corpus published as one dataset per variant, such as one per reading regime, is one row of the Dataset library: opening it asks which variant to open, and each variant you download is its own entry in **Select dataset**.

More public datasets are being added. [Suggest one](https://github.com/lacclab/scanpath-studio/issues/new?template=dataset_suggestion.md).

## In code

Each public dataset has a loader in the Python API and a flag on `scanpath-studio render`, which download the files on first use as the app does. See [Load the sample data and public datasets](https://lacclab.github.io/scanpath-studio/dev/api/#load-the-sample-data-and-public-datasets) and the [`render` input options](https://lacclab.github.io/scanpath-studio/dev/cli/#flags-input).

To add a public dataset to Scanpath Studio yourself, see [Adding a public dataset](https://github.com/lacclab/scanpath-studio/blob/main/docs/contributing-a-dataset.md).
