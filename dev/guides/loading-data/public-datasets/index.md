# Public datasets

In the desktop app or a local Python installation, choose **+** → **Open a public dataset**, or go to **Data Management** → **Dataset library**. Open a corpus to download its files. For **Needs setup**, get the files from the linked home page, then choose **Edit** and set **Data directory** to their folder. The online demo lists the datasets but cannot download them.

| Dataset                                     | Language            | Readers | Texts | Size    | Screen         | What it provides                                                                                                                                                                                                                   | License                         | Home page                                                                                    |
| ------------------------------------------- | ------------------- | ------- | ----- | ------- | -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------- | -------------------------------------------------------------------------------------------- |
| **PoTeC — Potsdam Textbook Corpus**         | German              | 75      | 12    | ~72 MB  | 1680 × 1050 px | Fixations and word boxes.                                                                                                                                                                                                          | Not stated; see its home page   | [github.com/DiLi-Lab/PoTeC](https://github.com/DiLi-Lab/PoTeC)                               |
| **OneStop Eye Movements**                   | English (L1)        | 360     | 330   | 1.4 GB  | 2560 × 1440 px | Fixations, word boxes, per-word reading measures and linguistic annotations, for every screen of a trial. One dataset per reading regime: Ordinary reading, Information seeking, Repeated reading, Information seeking (repeated). | CC BY 4.0 (texts: CC BY-SA 4.0) | [github.com/lacclab/OneStop-Eye-Movements](https://github.com/lacclab/OneStop-Eye-Movements) |
| **MECO — Multilingual Eye-movement Corpus** | English (mostly L2) | 1,205   | 12    | 67.9 MB | 1920 × 1080 px | Fixations with their recorded positions, and the word and line each was assigned to. MECO publishes no word positions, so the text is not shown.                                                                                   | Not stated; see its home page   | [meco-read.com](https://meco-read.com)                                                       |

**Size** is the space the files take on disk. **Screen** is the default canvas size. MECO uses 1920 × 1080 px because recording screens varied by lab. Its reports include fixation coordinates but no word positions, so the plots show fixations without text.

For a corpus with several variants, open its entry in **Dataset library** and choose a wave or reading regime. Each downloaded variant appears separately in **Select dataset**.

[Suggest a public dataset](https://github.com/lacclab/scanpath-studio/issues/new?template=dataset_suggestion.md).

## In code

For downloadable corpora, `scanpath-studio render` fetches missing files. In Python, pass `download=True` to the loader. For **Needs setup**, supply the folder containing the files you obtained. See [Load the sample data and public datasets](https://lacclab.github.io/scanpath-studio/dev/api/#load-the-sample-data-and-public-datasets) and the [`render` input options](https://lacclab.github.io/scanpath-studio/dev/cli/#flags-input).

To add a public dataset to Scanpath Studio yourself, see [Adding a public dataset](https://github.com/lacclab/scanpath-studio/blob/main/docs/contributing-a-dataset.md).
