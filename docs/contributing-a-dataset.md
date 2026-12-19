# Adding a public dataset

This page explains how to ship a public eye-tracking corpus with Scanpath
Studio, so that every user finds it in the **Dataset library** and on the
[Public datasets](guides/loading-data/public-datasets.md) page. It lists what a
new corpus needs, then walks through the corpora already there as worked
examples.

!!! tip "You probably don't need this page"
    To load a corpus **you already have**, you need no code. See
    [Data Management](guides/loading-data/index.md). This page is only for making a
    corpus appear as a built-in dataset for everyone. To ask for one instead,
    [suggest it](https://github.com/lacclab/scanpath-studio/issues/new?template=dataset_suggestion.md).

## Do you need an adapter?

If your corpus is two tables with recognizable column names, **no**. The generic
loader already takes a list or glob of files and auto-detects EyeLink, Gazepoint,
Tobii, SMI, Pupil Labs, OGAMA and snake_case columns.

An adapter handles what the generic loader can't guess: files to pick out of a
larger release, many per-trial files to concatenate, word boxes shared by every
participant, or fixations whose positions must be reconstructed. If your corpus
has none of these problems, open an
[issue](https://github.com/lacclab/scanpath-studio/issues) that describes its
shape before you write code. The generic loader often handles it already.

## Where the data lives

No corpus-sized data goes into the installed package. A new corpus is either
**downloaded on demand** into a folder the user picks or **read from a folder
the user already has**. Both look the same to the user: one row in the Dataset
library and one `load_*` function.

## What an adapter provides

All of this goes in
[`datasets.py`](https://github.com/lacclab/scanpath-studio/blob/main/scanpath_studio/datasets.py),
which imports **no Streamlit**, because it has to work from a plain script.

**1. A raw-frames function.** This is the required entry point.

```python
def <corpus>_raw_frames(root, *, download=False, ...) -> tuple[pd.DataFrame, pd.DataFrame]:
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

**2. A normalized loader**, `load_<corpus>(root, ...)`, which calls
[`load_scanpath_data`][scanpath_studio.api.load_scanpath_data] with your raw
frames. Pass explicit schema dicts when the corpus' column names are stable;
omit them to let auto-detection run.

By default your dicts bind only the **headless** loader. The app takes the raw
frames and runs auto-detection, as for an upload. Detection has to find the
same mapping, or your users open the corpus and have to fix the mapping by
hand. Check it:

```python
words, fixations = datasets.<corpus>_raw_frames("data/<Corpus>")
assert data.validate_word_schema(data.propose_word_schema(words)) == []
assert data.validate_fix_schema(data.propose_fix_schema(fixations)) == []
```

If a column can't be guessed, add its name to the field's `candidates` in
`data_fields.py` instead of renaming it in your loader. That fixes it for every
corpus that uses the same convention. When the column names can't give the
right mapping, give the app's registry entry
`declared_schemas=(word_schema, fix_schema)`, and the app maps through your
dicts instead.

**3. Register any extra column you add.** Normalization builds a new frame and
drops, without a warning, any column it doesn't recognize. A corpus-specific
column, such as participant metadata, a stimulus image path or a genre, needs a
row in `data.WORD_OPTIONAL_FIELDS` / `FIX_OPTIONAL_FIELDS`:

```python
WORD_OPTIONAL_FIELDS = [
    # ... the existing rows ...
    ("stimulus_font_px", "stimulus_font_px", "numeric", "meta"),
    ("comprehension_questions", "comprehension_questions", "passthrough", "meta"),
]
```

Without the row, the column is gone by the first plot, with no error.

**4. A presence check**, `<corpus>_present(root)`. It only checks that paths
exist and reads no files, so the app can show found or missing before any slow
load. Make it **strict**. A lenient check passes a partial tree that then fails
during the load. A strict one lets the app offer the Download button that fixes
it.

**5. A downloader**, `download_<corpus>(root)`, if the data can be downloaded
publicly. Skip files already present. Download to `<name>.part` and rename it
into place, so an interrupted download never passes the presence check. Print
the URL, and download from the corpus' **own** host. Scanpath Studio does not
mirror anyone's data. Pin each file to a version and its size, and check the
download against both, so two users never get two corpora under one name.

**6. The presentation monitor** as a constant, `<CORPUS>_MONITOR = (width,
height)`. It makes the plot true to scale.

## Wiring it into the app

Two additions to `dataset_registry.py`: a loader `_load_<corpus>_source(...)` that renders the
corpus' controls and returns raw frames, and one entry in
`PUBLIC_DATASET_REGISTRY`, the dict that holds the corpora fixed at import
time:

```python
"<Corpus> — <Full name>": dict(
    loader=_load_<corpus>_source,
    files_present=_<corpus>_files_present,  # the dataset table's Status
    folder=_<corpus>_folder,                # where the files are
    download_files=_<corpus>_download_files,  # and which they are
    downloadable=True,             # missing files read "Not downloaded"
    monitor=<CORPUS>_MONITOR,      # the recording screen, in px
    short="<Corpus>",              # what the picker and the library show
    language="<Language>",
    size="<N> participants · <M> texts",
    description="<One sentence: who read what, and how>.",
    link="https://…",              # the corpus' home page
    download_size="~<N> MB",       # on disk once downloaded
    provides="<The tables it brings, and anything reconstructed>.",
    license="<The corpus' license>",
    published_counts={             # the row before anyone opens it
        "Participants": ...,
        "Texts": ...,
        "Trials": ...,
    },
    published_counts_source="<Which published document each count is from>.",
),
```

`files_present` wraps your `<corpus>_present` check, and `downloadable` says
whether the app can fetch what is missing (*Not downloaded*) or the user has to
supply it (*Needs setup*). On a server that downloads nothing, such as the
hosted app, a missing corpus reads *Opens in the desktop app*.

**`published_counts` describes the corpus as published.** In
`published_counts_source`, say which published document each count came from,
and say so when you measured one yourself. The dataset list shows these counts
until the dataset is opened. Then it shows what loaded and flags any count
where the load exceeds the published one. `reading_note` is the one sentence
about the data's origin shown with the dataset on the **Data Management** page.
Use it for anything that changes how a figure is read, such as reconstructed
positions or synthesized samples.

`language`, `published_counts`, `download_size`, `monitor`, `provides`,
`license` and `link` also fill the corpus' line on the
[Public datasets](guides/loading-data/public-datasets.md) page, which the docs
build generates from the registry. Give every one of them, so the corpus is
described like every other.

**A corpus in several variants.** Each entry is **one dataset**. A corpus that
ships in several variants gets one entry per variant, named by what differs
between them, and each entry names its corpus as `family="<key>"` with its
`variant="<label>"`. One `PUBLIC_DATASET_FAMILIES` entry describes the corpus
as a whole: its `name`, `short`, `variant_kind`, `language`, `link`, `license`,
`provides`, `download_size`, and the `published_counts` that do not add up over
its variants (participants, texts). The Dataset library then lists the corpus
as one row that asks for the variant when it is opened; trials and fixations
are summed over the variants. Every variant keeps its own name in **Select
dataset**, its own link token, settings and annotations.

**Read the registry through `public_dataset_registry()`, not the dict.** The
function returns the static entries above *and* any entry built at runtime.
The dict holds only the fixed corpora, so code that reads it directly misses
the rest. Name `PUBLIC_DATASET_REGISTRY` only to *add* an entry to it, as
above.

Use the shared helpers in the loader so every corpus looks the same:
`_dataset_dir_input` (the folder box, the folder-picker button, and the
*Expected files* tree, which you write as a `_<CORPUS>_STRUCTURE_MD` constant) and
`_dataset_access_status` (found or missing, and the ⬇ Download button). Wrap
the read in a module-level `@st.cache_data` function keyed on plain strings.
When the data isn't there, `return load_sample_data()`, so the app stays
usable. Put the default directory in `constants.py` as `<CORPUS>_DEFAULT_DIR`.

## The other three surfaces

A dataset is a user-facing feature, so the project's rule to expose a feature
on every surface applies. The library row is one of four:

- **Headless API**: `load_<corpus>` plus a lazy re-export in `__init__.py`
  (`__all__` and `_DATASET_EXPORTS`), and a `:::` autodoc block in
  [`docs/api.md`](api.md).
- **CLI**: a `--<corpus> DIR` flag in `render`'s input group, added to the
  check that allows one input only, so it can't be combined with `--sample`.
  Its screen goes in `code_snippet.source_canvas`, so `render` draws it to
  scale without `--canvas`.
- **Deep link / Share**: this comes with the registry entry.
  `?source=corpus&corpus=<slug>` names any entry `public_dataset_registry()`
  returns, by a slug made from the entry's `short`. Check that your `short`
  gives a slug no other entry has. A slug that two entries share is dropped
  from both, so neither can be shared by link. Register the source in
  `SHAREABLE_SOURCES` only if it needs its **own** token, and add any
  per-corpus options to `apply_url_preset` / `_build_share_query`.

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
  MIT. A GPL dependency isn't acceptable.

## Tests

Cover the loader against a tiny corpus-shaped tree built in `tmp_path`,
and assert the normalized output: IDs, word text, reconstructed coordinates
and durations. Also test the failure paths: an unknown text ID raises
`ValueError`, a missing file raises a `FileNotFoundError` whose message tells the
user what to do, and `<corpus>_present` returns `False` on a partial tree.

`tests/test_apptest.py` loops over the whole registry and checks that each
loader boots the app cleanly, so it picks up your entry. **Add your
`<CORPUS>_DEFAULT_DIR` to the tuple of constants it monkeypatches to an empty
`tmp_path`.** Without that, the test reads your real data directory, and its
result depends on what the machine has downloaded.

If your adapter merges side data (participant metadata, comprehension
questions, images), add one test per surface, including the case where the
file is absent and the column is missing.

Two rules hold for every test. **Tests never use the network**: monkeypatch
the downloader or build the tree directly. **Expected values are computed by
hand**, not copied from what the code printed.

## Worked examples

The corpora already in the registry show each part of the contract on real
data.

| Corpus | The problem its adapter solves |
| --- | --- |
| **PoTeC** | 900 per-trial files to concatenate, word boxes with no participant column, and fixations with **no coordinates**. Their x/y is reconstructed from the character each fixation landed on. |
| **OneStop** | Picking the right regime × part files out of the OSF release, and keeping the parts of one trial from colliding. The columns themselves are already fine. |
| **MECO** | Reports saved only as R data files, and **no word boxes**. `rda.py` reads the files; `_meco_word_boxes` rebuilds each word's box from the letter cells popEye assigned its fixations to, and places the words nobody fixated from the word report. |

### PoTeC: a corpus in one dataset

PoTeC is the smallest complete adapter. In `datasets.py`, read it in this order:
`download_potec` (download) → `potec_present` (check) → `_potec_words` (reads
`text_id` from the file name, and `line` by mapping word positions through the
character boxes) → `_potec_fixations` (concatenates the per-trial files and
places x/y at the character-box centers, which gives PoTeC its landing
positions) → `potec_raw_frames` → `load_potec`. Then `_load_potec_source`
in `dataset_registry.py`, its registry entry, and the `potec_root` test tree in
`tests/test_dataset_support.py`.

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

Its registry entry gives `declared_schemas=(POTEC_WORD_SCHEMA, POTEC_FIX_SCHEMA)`.
A trial is one participant's reading of a text, so its fixations' Trial ID is
`["reader_id", "text_id"]`, where detection would pick the text alone. Its
`reading_note` says that fixation positions are reconstructed, the one fact
that changes how its figures are read.

### OneStop: a corpus in several variants

OneStop is one dataset per reading regime, each holding every part (screen) of
its trials. `onestop_regime_parts` lists the parts a regime's readers saw, and
`download_onestop` fetches each part's interest-area and fixation reports,
pinned by version and size, into one folder the regimes share. In `dataset_registry.py`,
`_onestop_regime_entry` builds the four registry entries, each with
`family="onestop"` and its regime as `variant`, and
`PUBLIC_DATASET_FAMILIES["onestop"]` describes the corpus as a whole, with the
release's participant count. Each regime publishes the figures this app
counted from the pinned reports, since the corpus publishes figures for the
whole release only. The regimes keep their own `?source=` tokens
(`ONESTOP_REGIME_SOURCE_TOKENS`), because a token also names Compare's
dataset B.

## Submitting it

Send one pull request with all of it: the adapter, any optional-field rows in
`data.py`, the loader and registry entry, the default directory, the CLI
flag, the API re-export and the tests. In the PR description state the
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
