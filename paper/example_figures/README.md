# Example figures for the paper

The PDFs that go into the manuscript's `figures/` folder: Figure 1's current
render (made by `paper/paper_fig_workflow.py`) and one per example
figure in Section 2 (data loading, static views, replay, several readings of
one text, multiple trials, Corpus Analysis summaries (by text, two groups by word, word
length and frequency),
annotations, interactive replay export).

Each figure is made from the app: app settings files, Corpus Analysis recipes,
the example study and, where the figure needs it, made-up readings written with
the example study's generator. The scripts and inputs that rebuild them are
not in the repository yet; until they are, these PDFs are the reference copies.

`update_captions.py` swaps the compare-trials and corpus captions in the
manuscript when those two figures are replaced (it checks the old caption first).
