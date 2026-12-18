# Figure 1's data and settings

Every panel of Figure 1 is drawn from these files, so each one can be made again in
Scanpath Studio. `paper/figure1_inputs.py` writes them, and
`paper/paper_fig_workflow.py` draws the figure from them.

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
| Illustration | `sentence/settings/illustration.json` |

From the command line:
`scanpath-studio render --words sentence/words.csv --fixations sentence/fixations.csv --settings sentence/settings/scanpath.json -o scanpath.pdf`.
In Python: `figure_from_settings(words, fixations, "sentence/settings/scanpath.json")`.

## Corpus Analysis panels

`texts/` holds the example study's Words and Fixations tables, with its texts named
Text 1 to Text 4 and its reader groups named Native and Non-native.
