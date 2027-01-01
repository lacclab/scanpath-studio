# Adding a public dataset

This page explains how to ship a public eye-tracking corpus with Scanpath
Studio, so that every user finds it in the **Dataset library** and on the
[Public datasets](https://lacclab.github.io/scanpath-studio/guides/loading-data/public-datasets/) page. It lists what a
new corpus needs, then walks through the corpora already there as worked
examples.

> If you already have the files and want to open them, see
> [Data Management](https://lacclab.github.io/scanpath-studio/guides/loading-data/).
> To request a built-in dataset,
> [suggest it](https://github.com/lacclab/scanpath-studio/issues/new?template=dataset_suggestion.md).

## Do you need an adapter?

If your corpus is two tables with recognizable column names, **no**. The generic
loader already takes a list or glob of files and auto-detects EyeLink, Gazepoint,
Tobii, SMI, Pupil Labs, OGAMA, popEye and snake_case columns.

An adapter handles what the generic loader can't guess: files to pick out of a
larger release, many per-trial files to concatenate, word boxes shared by every
participant, or fixations whose positions must be reconstructed. If your corpus
has none of these problems, open an
[issue](https://github.com/lacclab/scanpath-studio/issues) that describes its
shape before you write code. The generic loader often handles it already.

## Where the data lives

Keep the files outside the package. A corpus can download from its own host
on first use or read files the user obtained separately. Either way, the user
chooses a folder and opens the dataset from the Dataset library.

<a name="the-three-files-you-touch"></a>

## Two source files

1. In **`scanpath_studio/dataio/<key>.py`**, define the loader
   `load_<key>` and a `PublicCorpus` named after the key in uppercase.
   MECO uses `meco.py`, `load_meco` and `MECO`.
2. In **`scanpath_studio/dataio/corpus_keys.py`**, add the module name
   (for example, `"meco"`) to `PUBLIC_CORPUS_KEYS` in library order.

The same entry supplies the Python export, the [API reference](https://lacclab.github.io/scanpath-studio/api/#load-the-sample-data-and-public-datasets),
the [public datasets table](https://lacclab.github.io/scanpath-studio/guides/loading-data/public-datasets/), the
Dataset library, Share, `render --<key>`, Compare, annotations and citations.
Add tests for the loader, review the registry snapshot and write a changelog
entry. The shared tests already exercise every registered corpus.

## The loader

The functions are found by name, from the corpus' `key`. The module imports
**no Streamlit**, because it has to work from a plain script. Each function
takes the folder first, and the dataset's `options` as keywords.

**1. A raw-frames function.** This is the required entry point.

```python
def <corpus>_raw_frames(root, ...) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Raw (pre-normalization) (words, fixations) frames."""
```

It returns the two tables **before** normalization, under the corpus' column
names. The app runs them through the same auto-detect and normalize pipeline as
an upload, so the column mapping under **Data Management** → **Edit dataset** →
**Data tables & column mapping** still appears and stays editable. Read the
whole corpus, since the trial filters do the narrowing. Never write anything:
writing is the downloader's job.

When something is missing, raise `FileNotFoundError` with a message that says
what to do. The app shows the message as written on the **Data Management**
page, so it is the error the user sees.

**2. A normalized loader**, `load_<corpus>(root, *, download=False,
names="source", ...)`, which passes your raw frames to
`normalize_<corpus>(words, fixations, *, names)`. That one calls
[`load_scanpath_data`](https://lacclab.github.io/scanpath-studio/api/#scanpath_studio.api.load_scanpath_data). Pass explicit
schema dicts when the corpus' column names are stable; omit them to let
auto-detection run.

By default your dicts bind only the **headless** loader. The app takes the raw
frames and runs auto-detection, as for an upload. Detection has to find the
same mapping, or your users open the corpus and have to fix the mapping by
hand. Check it:

```python
words, fixations = <corpus>.<corpus>_raw_frames("data/<Corpus>")
assert data.validate_word_schema(data.propose_word_schema(words)) == []
assert data.validate_fixation_schema(data.propose_fixation_schema(fixations)) == []
```

If a column can't be guessed, add its name to the field's `candidates` in
`data_fields.py` instead of renaming it in your loader. That fixes it for every
corpus that uses the same convention. When the column names can't give the
right mapping, give the `PublicCorpus` `schemas=(word_schema, fixation_schema)`, and
the app maps through your dicts instead.

**3. Keep extra columns.** For fields specific to this corpus, declare
`keep_columns` on its `PublicCorpus` and pass the same tuple to
`load_scanpath_data` in the normalizer. The main view, Compare and Python
then keep these fields under their original names alongside any recognized
optional fields. For example, MECO uses `keep_columns=("lang", "ia", "assigned_line")`
to keep the lab, assigned word and assigned line.

If a column needs the same conversion or renaming across datasets, add it
to `data.WORD_OPTIONAL_FIELDS` or `data.FIX_OPTIONAL_FIELDS` instead.

**4. A presence check**, `<corpus>_present(root)`. It only checks that paths
exist and reads no files, so the app can show found or missing before any slow
load. Make it **strict**. A lenient check passes a partial tree that then fails
during the load. A strict one lets the app tell the user which files to supply.

### Files obtained by the user

When users must obtain permission or sign in to the corpus host, set
`downloads=lambda _options: False` on the `PublicCorpus`. Provide the host's
`link`, explain where to point **Data directory** in `folder_help`, and
describe the required files in `expected_files`. The library shows **Needs
setup** until those files are present. The app leaves the files in place
and offers no download or deletion. Omit the loader's `download` keyword
and skip steps 5 and 6.

For a corpus with both kinds of access, make `downloads` a function of
the dataset's options. Test both paths, including a missing folder.

### Files downloaded by the app

**5. The files**, `<corpus>_files(root)`: every file the corpus keeps in the
folder. The app shows their size and deletes them when the user removes the
corpus, so list only what the downloader and the loader write.

**6. A downloader**, `download_<corpus>(root)`. Skip files already present, and
fetch each other one with `datasets.fetch_to_file`, which writes it beside its
place and renames it, so an interrupted download never passes the presence
check. Download from the corpus' **own** host. Scanpath Studio does not
mirror anyone's data. Pin each file to a version and its size, and check the
download against both, so two users never get two corpora under one name.

## The description

The `PublicCorpus` at the end of the module says the rest:

```python
<CORPUS> = PublicCorpus(
    key="<corpus>",                # names the functions above and `--<corpus>`
    short="<Corpus>",
    datasets=(
        PublicDataset(
            choice="<Corpus> — <Full name>",  # stored in links and files: never change it
            short="<Corpus>",      # what the picker and the library show
            language="<Language>",
            size="<N> participants · <M> texts",
            description="<One sentence: who read what, and how>.",
            download_size="~<N> MB",          # on disk once downloaded
            published_counts={"Participants": ..., "Texts": ..., "Trials": ...},
            published_counts_source="<Which document each count is from>.",
        ),
    ),
    link="https://…",              # the corpus' home page
    provides="<The tables it brings>.",
    license="<The corpus' license>",
    citation=CorpusCitation(...),  # the paper `cite`, exports and the library name
    screen=(1680, 1050),           # the recording monitor in px, for true scale
    folder="data/<Corpus>",
    folder_help="<What the folder box asks for>",
    expected_files=lambda: "**Expected files**: …",
    cli_help="<What `render --<corpus> DIR` loads, and how its IDs read>",
)
```

[`corpus_spec.py`](https://github.com/lacclab/scanpath-studio/blob/main/scanpath_studio/dataio/corpus_spec.py)
documents every field. The ones that need care:

- **`published_counts` describes the corpus as published.** Say in
  `published_counts_source` which document each count came from, and say so when
  you measured one yourself. The dataset list shows these counts until the
  dataset is opened. Then it shows what loaded and flags any count where the
  load exceeds the published one.
- **`reading_note`** is the one sentence about the data's origin shown on the
  **Data Management** page. Use it for anything that changes how a figure is
  read, such as fixations reassigned to another line.
- **`short`** makes the link: `?source=corpus&corpus=<slug>`.
- **`screen_assumed=True`** marks a default canvas when the recording screen
  is unknown or varies between labs.
- **`options`** are the loader keywords `render` offers as `--<corpus>-<flag>`,
  one `LoaderOption` each.
- **`narrow`** turns the readings a `render` run names into loader keywords, so
  drawing one trial doesn't read the whole corpus.

**A corpus in several variants.** Each variant is **one dataset**, with its own
name in **Select dataset**, its own link, settings and annotations. List one
`PublicDataset` per variant, each with its `variant` key, its `variant_label`
and the `options` that load it, and describe the corpus as a whole in
`family=CorpusFamily(...)`, with the counts that do not add up over its variants
(participants, texts). The Dataset library then lists the corpus as one row that
asks for the variant when it is opened; trials and fixations are summed. Where
each variant has its own paper, give the `citation` to the datasets.

## Licensing

The corpus must be publicly available under a license that permits what the
adapter does: reading it and, for a downloader, downloading it from its own
host for the user.

- **No corpus data is vendored into this repository.** The one exception is the
  sample data, a subset of OneStop under OneStop's own license, cited in the
  README and written into every bundle exported from it, so the attribution
  travels with the data.
- **Downloads point at the corpus' own host**, using the file IDs those
  projects publish.
- **Ported code is separate.** If your adapter ports logic from the corpus'
  tooling, add a `NOTICE` entry and check that the license is compatible with
  GPLv3: MIT, BSD (2- or 3-clause), Apache 2.0, CC BY 4.0, CC BY-SA 4.0 and
  GPLv3 are; GPLv2-only and non-commercial licenses aren't. Ask first about
  AGPL code, and don't put ported code into anything the app writes to exported
  files: `NOTICE` lets people share those under any terms, which only the app's
  own authors can allow.

## Tests

Cover the loader against a tiny corpus-shaped tree built in `tmp_path`,
and assert the normalized output: IDs, word text, reconstructed coordinates
and durations. Also test the failure paths: an unknown text ID raises
`ValueError`, a missing file raises a `FileNotFoundError` whose message tells the
user what to do, and `<corpus>_present` returns `False` on a partial tree.

`tests/test_corpora.py` and `tests/test_apptest.py` run over every corpus in the
list, so yours is covered there with no edit: its description, screen, link,
citation and snippets, and that the app boots with its files missing. After
adding it, regenerate the snapshot in `tests/fixtures/` with
`uv run python tests/test_dataset_registry.py` and review its diff.

If your adapter merges side data (participant metadata, comprehension
questions, images), add one test per surface, including the case where the
file is absent and the column is missing.

Two rules hold for every test. **Tests never use the network**: monkeypatch
the downloader or build the tree directly. **Expected values are computed by
hand**, not copied from what the code printed.

## Worked examples

The corpora already there show each part on real data. Each is one file.

| Corpus | The problem its adapter solves |
| --- | --- |
| **PoTeC** | 900 per-trial files to concatenate, word boxes with no participant column, and fixations **published twice**: corrected files with the word each one counts for, and uncorrected files with its recorded x/y. |
| **OneStop** | Picking the right regime × part files out of the OSF release, and keeping the parts of one trial from colliding. The columns themselves are already fine. |
| **MECO** | Reports saved only as R data files, which `rda.py` reads, and **no published word positions**. The app shows the recorded fixations without the text, as it doesn't work out positions a release leaves out. |

### PoTeC: a corpus in one dataset

PoTeC is the smallest complete corpus. Read `potec.py` in this order:
`download_potec` (download) → `potec_present` (check) → `_potec_words` (reads
`text_id` from the file name, and `line` by mapping word positions through the
character boxes) → `_potec_fixations` (concatenates the per-trial files and
takes each fixation's recorded x/y from the uncorrected files) → `potec_raw_frames` → `load_potec` → `POTEC`. Its tests build a tiny
tree with the `potec_root` fixture in `tests/test_dataset_support.py`.

Its schema dicts are the model. `participant=None` marks the Words table as one
layout shared by every participant, with no participant column:

```python
POTEC_WORD_SCHEMA = dict(
    participant=None,
    trial="text_id",
    text_id="text_id",
    word_id="aoi",
    text="word",
    line="line",
    left="start_x",
    right="end_x",
    top="start_y",
    bottom="end_y",
)
```

`POTEC` gives `schemas=(POTEC_WORD_SCHEMA, POTEC_FIX_SCHEMA)`.
A trial is one participant's reading of a text, so its fixations' Trial ID is
`["reader_id", "text_id"]`, where detection would pick the text alone. Its
`reading_note` says that some fixations can sit away from the word they count for,
the one fact that changes how its figures are read.

### OneStop: a corpus in several variants

OneStop is one dataset per reading regime, each holding every part (screen) of
its trials. In `onestop.py`, `onestop_regime_parts` lists the parts a regime's
readers saw, and `download_onestop` fetches each part's interest-area and
fixation reports, pinned by version and size, into one folder the regimes share.
`_dataset` builds the four datasets, and `ONESTOP.family` describes the corpus as
a whole, with the release's participant count. Each regime publishes the figures
this app counted from the pinned reports, since the corpus publishes figures for
the whole release only. The regimes keep `?source=` tokens of their own
(`link_token`), which a new corpus doesn't need.

## Submitting it

Send the module, its entry in `corpus_keys.py`, the tests and the reviewed
snapshot in one pull request. In the PR description state the
corpus' **license**, a **citation**, its **public URL**, and its **on-disk
size**.

Before you open it:

```bash
uv sync --extra test --extra lint --extra docs
uv run --extra test pytest
uv run --extra lint ruff check .
uv run --extra lint ruff format .
uv run --extra docs mkdocs build --strict
```

Add a changelog entry as a file in `changelog.d/` (its README says how), and see
[Contributing](https://github.com/lacclab/scanpath-studio/blob/main/CONTRIBUTING.md)
for the rest of the development setup.
