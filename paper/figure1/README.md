# Figure 1's data and settings

The settings and recipes here reproduce each panel in Scanpath Studio.
`paper/figure1_inputs.py` writes the tables and the Scanpath View settings.
It leaves the two Corpus Analysis recipes intact.

## Rebuild the complete figure

From the repository root, with a Chromium browser available to Kaleido, run

```bash
uv run --with pymupdf --with matplotlib --with qtawesome python paper/paper_fig_workflow.py
```

The script uses Carlito Regular and Bold from MacTeX or the system fonts.
To select a particular copy, set `PAPER_CARLITO_DIR` to the folder containing
`Carlito-Regular.ttf` and `Carlito-Bold.ttf`. Matplotlib supplies DejaVu Sans Mono
for the sentence. The script loads the fonts for this render only.

The output is `paper/figures/fig_scanpath_studio_workflow.pdf` unless you set
`PAPER_FIGURES_DIR`. The script checks the fonts and text in each cropped panel
before replacing an existing PDF. If you change a panel's layout, check its
crop in `CROPS` in `paper_fig_workflow.py` and inspect the rebuilt figure at
manuscript size. Font and browser versions can slightly change text placement.

## Scanpath View panels

`sentence/` holds a made-up sentence and two made-up readings of it (participants
P1 and P2, trials "Trial 1" and "Trial 2").

1. Add `sentence/words.csv` and `sentence/fixations.csv` as a dataset.
2. Open a panel's settings file with **Share → Settings file**:

| Panel | Settings file |
| --- | --- |
| Main scanpath | `sentence/settings/scanpath.json` |
| Compare trials | `sentence/settings/compare.json` |
| Heatmap | `sentence/settings/heatmap.json` |
| Gaze over time | `sentence/settings/time.json` |
| Schematic scanpath (the app's Illustration view) | `sentence/settings/illustration.json` |

From the command line:
`scanpath-studio render --words sentence/words.csv --fixations sentence/fixations.csv --settings sentence/settings/scanpath.json -o scanpath.pdf`.
In Python: `figure_from_settings(words, fixations, "sentence/settings/scanpath.json")`.

## Corpus Analysis panels

`texts/` holds the passage rows of a made-up study's Words and Fixations tables
(`tests/fixtures/made_up_study`), without the comprehension questions. The texts are named Text 1 to
Text 4 and the reader groups are Native and Non-native.
Each recipe includes the panel's **Chart layout**. To save a recipe, open
**Table and downloads** in Texts or **Download results** in Groups, then
choose **Download recipe (JSON)**.

| Panel | View | Recipe |
| --- | --- | --- |
| By text | Texts → Total fixation duration, Spread set to SD | `texts/recipes/by_text.json` |
| By word, two groups | Groups → Overlaid word profiles, Text 3, groups Native and Non-native, spread set to SD | `texts/recipes/two_groups.json` |

The error bars span one sample standard deviation on either side of the mean
across six readers. The bands show the same statistic at each word within
each group of three readers. The vertical axis starts at zero, so the plot
omits the portions of the bands below zero.

Rerun one and draw its chart:
`scanpath-studio recipe texts/recipes/two_groups.json --words texts/words.csv --fixations texts/fixations.csv -o two_groups.csv --figure two_groups.pdf`.
In Python: `plot_analysis_recipe(recipe, run_analysis_recipe(recipe, words, fixations))`.
