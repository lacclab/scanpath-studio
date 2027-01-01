# Manuscript scripts

These scripts rebuild the case-study figures, descriptive statistics and runtime
table using the package's figure builders and analysis functions. Use the
software revision and data from the manuscript revision you are reproducing.
Runtime measurements also depend on the machine.

## Running

Run from the repository root so the package and its environment resolve:

```bash
uv run python paper/paper_figs.py
```

Rendered figures land in `paper/figures/`. To write straight into a manuscript
tree instead, set `PAPER_FIGURES_DIR`:

```bash
PAPER_FIGURES_DIR=../overleaf/figures uv run python paper/paper_figs.py
```

## What each script produces

| Script | Output | Data needed |
| --- | --- | --- |
| `paper_figs.py` | `fig_scanpath`, `fig_comparison`, `fig_replay` | sample data (none) |
| `paper_fig_architecture.py` | `fig1_architecture.pdf` | none |
| `paper_fig_workflow.py` | `fig_scanpath_studio_workflow.pdf` (run with `uv run --with pymupdf --with matplotlib --with qtawesome`) | `figure1/` (written by `figure1_inputs.py`; see `figure1/README.md`) |
| `paper_fig_overview.py` | `fig_overview.pdf`, and `fig_overview_preprocessing.pdf` with Preprocessing crossed out (run with `uv run --with pymupdf --with matplotlib --with qtawesome`; needs Figure 1's Carlito font, with Carlito Italic beside it) | the made-up readings in `overview/` (written with `--inputs`) and the OneStop questions in `corpus_texts/` |
| `paper_fig_corpus_features.py` | `fig_corpus_features.pdf` (run with `uv run --with pymupdf --with matplotlib`; needs Figure 1's Carlito font) | the interest area reports of both OneStop reading conditions under `data/OneStop` |
| `paper_fig_static_views.py` | `fig_static_views.pdf` (run with `uv run --with pymupdf --with matplotlib`; needs Figure 1's Carlito font) | one OneStop question screen in `static_views/` |
| `paper_fig_potec.py` | `fig_potec` | a local PoTeC copy under `data/PoTeC` |
| `paper_fig_drift.py` | `fig_drift` | PoTeC under `data/PoTeC` |
| `paper_fig_corpus.py` | `fig_corpus` | full OneStop under `data/OneStop` (`onestop.download_onestop`) |
| `paper_stats.py` | descriptive statistics + a check of the reading measures | sample data (none) |
| `paper_positions.py` | the technical validation: drawn positions of fixations and areas of interest on the paragraph screens of the sample trials against the EyeLink Data Viewer reports (the SVGs stay in `paper/figures/positions/`) | sample data (none) |
| `paper_text.py` | the technical validation: the text drawn by the app against the images shown to participants, on the paragraph screens of the sample trials (the drawn images stay in `paper/figures/text/`; run with `uv run --with scikit-learn`) | sample data (none), on a computer with the font Lucida Sans Typewriter |
| `paper_timings.py` | the runtime table (run with `uv run --with playwright`; the pictures behind each time stay in `paper/figures/timings/`) | the downloaded PoTeC, MECO (L2, wave 1) and OneStop ordinary-reading files under `data/` (none for `--only launch`) |
| `paper_ui_screenshots.py` | `fig_interface`, `fig_interface_numbered`, `fig_ui_*` | a **running app** to point a browser at (see below) |

To reproduce `fig_corpus_features`, use
the [same fonts and Chromium setup as Figure 1](figure1/README.md).

```bash
uv run --with pymupdf --with matplotlib python paper/paper_fig_corpus_features.py
```

It reads two reports, from `data/OneStop/` or the directory that `ONESTOP_ROOT`
names: `ia_Paragraph_ordinary.csv.zip` and
`ia_Paragraph_information_seeking.csv.zip`. Every panel is a Corpus Analysis
chart of all first readings of the 324 passages. Panels (a) to (d) are drawn as
with **Spread** or **Error bars** set to **None**. The script converts OneStop's
word frequencies to the Zipf scale, and leaves out the words that wordfreq
doesn't know from the frequency panel.

The scripts for the public datasets look for their inputs relative to the working directory.
From the repository root, put the PoTeC checkout at `data/PoTeC/` (with its
`fixations_uncorrected`, which hold the recorded positions) and the two
ordinary-reading reports at these paths. Existing data directories can be
linked into place.

```text
data/OneStop/ia_Paragraph_ordinary.csv.zip
data/OneStop/fixations_Paragraph_ordinary.csv.zip
```

`paper_timings.py` opens the whole ordinary-reading dataset, so it also needs
the reports of its other screens. `onestop.download_onestop` fetches them with
`parts=onestop.onestop_regime_parts("ordinary")`. It also times MECO (L2, wave 1),
from `data/MECO/joint_l2_fixation_trimmed_report_2.2.rda`, which
`sps.load_meco("data/MECO", download=True)` fetches.

Run `uv run python paper/paper_fig_corpus.py` to check the OneStop figure.
The ordinary reports select passage `1_0_1_Adv` with 60 readers and 128 words.
The figure omits words 1 and 128 and shows 24 readers in panel A. Panel C
calculates each word's rate over readers with a recorded value for that flag.
The PNG includes the software and dataset citations.

For the interface screenshots, start the app in one terminal.

```bash
uv run streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8599
```

In another terminal, run the screenshot driver. It opens the running app in
headless Chromium.

```bash
PAPER_FIGURES_DIR=../overleaf/figures \
    uv run --with playwright python paper/paper_ui_screenshots.py
```

Install Playwright's browser with `uv run --with playwright playwright install chromium`,
or set `PAPER_CHROME` to an existing Chrome binary. Set `PAPER_APP_URL` to
capture another running instance. The default is `http://localhost:8599`.
The filenames `fig_interface`, `fig_interface_numbered` and `fig_ui_*` are reserved for screenshots.
`fig_interface_numbered` is the Scanpath View with a trial filter in use and a
numbered badge on each of its regions.

## Notes

- Run `SCANPATH_EXPERIMENTAL=1 uv run python paper/paper_stats.py` for the
  experimental reading measures. The validation reassigns fixations from the
  recorded word rectangles and compares the resulting measures with the
  EyeLink IA report on the demo's paragraph screens: 3,786 word rows, 3,046
  fixations and 36 readings. The script prints how many words enter each
  comparison.
- The architecture PDF uses Matplotlib. Run
  `uv run --with matplotlib python paper/paper_fig_architecture.py`.
- The PoTeC and drift figures read the same local corpus. The drift figure
  applies the experimental Warp line-assignment algorithm to reader 0's
  reading of text b0.
- Figures are rendered through Kaleido, which needs a Chrome/Chromium binary
  (`plotly_get_chrome -y` once, locally).

For a small reproducible study with synthetic data, a tagged exclusion, a manuscript panel and a checked cohort CSV, see the [coauthor example](../scanpath_studio/sample_data/coauthor/README.md).
