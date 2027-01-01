# Python API

This example lists the first few readings in **Sample data** and saves one paragraph as an interactive HTML figure. The sample contains 36 trials from four readers in OneStop Eye Movements. An installed copy downloads the data on first use (about 13 MB).

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
print(sps.list_trials(words, fixations).head())
fig = sps.plot_scanpath(
    words, fixations, participant="l7_183", trial="l7_183_2_1_1_Ele", screen="Paragraph"
)
sps.save_figure(fig, "scanpath.html")
```

Open `scanpath.html` in your browser. To use your own recordings, replace `sps.load_sample_data()` with `sps.load_scanpath_data("ia.csv", "fixations.csv")` and choose IDs from `sps.list_trials(words, fixations)`. For a trial with several screens, use `sps.list_screens(words, fixations)` to find the screen ID. Omit `screen` for a single-screen trial.

Import the functions on this page from `scanpath_studio`. Pass [figure options](#figure-options) as keywords to the scanpath builders.

## At a glance

| Function                                                                                   | What it does                                                                                                                                                                                                                                                                                                                                |
| ------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Load your data**                                                                         |                                                                                                                                                                                                                                                                                                                                             |
| load_scanpath_data                                                                         | Load and normalize a Words table, a Fixations table, or both.                                                                                                                                                                                                                                                                               |
| ScanpathData                                                                               | The `(words, fixations)` frames `load_scanpath_data` returns, with their names.                                                                                                                                                                                                                                                             |
| propose_schema                                                                             | Find the column mapping auto-detection would use for a raw table.                                                                                                                                                                                                                                                                           |
| attach_stimulus_images                                                                     | Fill `image_path` from a folder of stimulus images, on frames already loaded.                                                                                                                                                                                                                                                               |
| load_raw_gaze                                                                              | Load and normalize a raw, sample-level gaze table, for `raw_gaze=`.                                                                                                                                                                                                                                                                         |
| choose_eye                                                                                 | The rows of one eye, `"L"` or `"R"`, of a loaded fixations or raw gaze table that names each row's eye, its fixations numbered again 1, 2, … per reading.                                                                                                                                                                                   |
| load_participant_metadata                                                                  | Load a participant-level metadata table: one row per participant.                                                                                                                                                                                                                                                                           |
| load_trial_metadata                                                                        | Load a trial-level metadata table: one row per trial.                                                                                                                                                                                                                                                                                       |
| load_text_metadata                                                                         | Load a text-level metadata table: one row per text.                                                                                                                                                                                                                                                                                         |
| **Load the sample data and public datasets { #load-the-sample-data-and-public-datasets }** |                                                                                                                                                                                                                                                                                                                                             |
| load_sample_data                                                                           | Load the sample data, normalized and ready to plot.                                                                                                                                                                                                                                                                                         |
| load_sample_raw_gaze                                                                       | Load recorded EyeLink gaze samples for every reading in the sample data.                                                                                                                                                                                                                                                                    |
| download_sample_data                                                                       | Download the sample data unless it is already here; the folder holding it.                                                                                                                                                                                                                                                                  |
| load_potec                                                                                 | Load PoTeC as normalized `(words, fixations)` frames, ready to plot.                                                                                                                                                                                                                                                                        |
| load_onestop                                                                               | Load OneStop as normalized `(words, fixations)` frames, ready to plot.                                                                                                                                                                                                                                                                      |
| load_meco                                                                                  | Load a wave of MECO's second-language reading data (MECO L2), ready to plot.                                                                                                                                                                                                                                                                |
| **Draw a scanpath**                                                                        |                                                                                                                                                                                                                                                                                                                                             |
| build_authored_scanpath                                                                    | Build normalized Words and Fixations frames from a hand-drawn scanpath.                                                                                                                                                                                                                                                                     |
| load_authored_scanpath                                                                     | Load every trial in a drawing draft as normalized Words and Fixations.                                                                                                                                                                                                                                                                      |
| sample_reading_draft                                                                       | One Sample data reading's paragraph as a drawing draft.                                                                                                                                                                                                                                                                                     |
| **Inspect**                                                                                |                                                                                                                                                                                                                                                                                                                                             |
| list_trials                                                                                | List every plottable trial: one row per participant and trial.                                                                                                                                                                                                                                                                              |
| list_screens                                                                               | List the ordered screens of multipart data, optionally for one trial.                                                                                                                                                                                                                                                                       |
| list_texts                                                                                 | The Texts table of 🗂️ Data Management, built from the recordings: one row per text, with its readers (*# Participants*), its words (*# Words*), the mean of each word feature over those words (*Mean word length (letters)*, counted from the words, and any feature the words bring, such as *Mean GPT-2 surprisal*) and the text itself. |
| run_analysis_recipe                                                                        | Recreate a corpus overview, text characteristics, per-word cohort profile, measure vs feature table or two-group word profile.                                                                                                                                                                                                              |
| combine_datasets                                                                           | Stack several datasets into one pool to compare, as Corpus Analysis' Groups → **Compare with datasets** stacks them.                                                                                                                                                                                                                        |
| **Plot**                                                                                   |                                                                                                                                                                                                                                                                                                                                             |
| figure_from_settings                                                                       | Draw the reading saved by Share → Settings file or an export bundle.                                                                                                                                                                                                                                                                        |
| plot_scanpath                                                                              | Build one trial's scanpath figure, by default in the app's Scanpath design.                                                                                                                                                                                                                                                                 |
| animate_scanpath                                                                           | Build the animated replay of one trial's scanpath, or of two to four on one clock.                                                                                                                                                                                                                                                          |
| compare_scanpaths                                                                          | Build a figure comparing two to four scanpaths: the app's **Compare** mode.                                                                                                                                                                                                                                                                 |
| CompareScanpath                                                                            | A scanpath after B in compare_scanpaths and animate_scanpath: C or D.                                                                                                                                                                                                                                                                       |
| render_trial_screens                                                                       | Render every screen of one multipart trial, each in its own coordinates.                                                                                                                                                                                                                                                                    |
| plot_corpus_figure                                                                         | Draw a Corpus Analysis chart from a tidy table.                                                                                                                                                                                                                                                                                             |
| plot_analysis_recipe                                                                       | Redraw the chart a Corpus Analysis recipe was saved beside, from its table.                                                                                                                                                                                                                                                                 |
| **Figure options**                                                                         |                                                                                                                                                                                                                                                                                                                                             |
| figure_options                                                                             | List figure options and their default values.                                                                                                                                                                                                                                                                                               |
| **Reproduce a figure in code**                                                             |                                                                                                                                                                                                                                                                                                                                             |
| figure_code                                                                                | Write the API or CLI code that reproduces a figure.                                                                                                                                                                                                                                                                                         |
| **Save**                                                                                   |                                                                                                                                                                                                                                                                                                                                             |
| save_figure                                                                                | Save a figure as HTML, PNG, SVG or PDF, or a replay as GIF or MP4.                                                                                                                                                                                                                                                                          |
| publication_figure                                                                         | Prepare one Plotly figure to edit and export.                                                                                                                                                                                                                                                                                               |
| save_publication                                                                           | Save an editable publication project or its physical-size SVG, PDF, PNG, TIFF or MP4.                                                                                                                                                                                                                                                       |
| save_panel_proof                                                                           | Save a split comparison as an SVG with its manuscript width in millimetres.                                                                                                                                                                                                                                                                 |
| save_figure_layers                                                                         | Save a scanpath figure as one file per layer, for editing.                                                                                                                                                                                                                                                                                  |
| export_bundle                                                                              | Write many trials' figures, replay videos and tables into one ZIP, as the app's Export bundle.                                                                                                                                                                                                                                              |
| bundle_code                                                                                | Write the API or CLI code that exports many trials' figures and videos.                                                                                                                                                                                                                                                                     |
| ExportOptions                                                                              | What an export bundle holds: the choices of the app's **Export bundle**.                                                                                                                                                                                                                                                                    |
| AllTrials                                                                                  | Every trial the bundle is given.                                                                                                                                                                                                                                                                                                            |
| OneTrial                                                                                   | One participant's reading of one trial.                                                                                                                                                                                                                                                                                                     |
| SomeTrials                                                                                 | The trials listed, whoever read them.                                                                                                                                                                                                                                                                                                       |
| OneParticipant                                                                             | Every trial one participant read.                                                                                                                                                                                                                                                                                                           |
| OneText                                                                                    | Every reading of one text.                                                                                                                                                                                                                                                                                                                  |
| **Recovery cache**                                                                         |                                                                                                                                                                                                                                                                                                                                             |
| add_dataset                                                                                | Add a dataset to the app's dataset list from a script.                                                                                                                                                                                                                                                                                      |
| app_link                                                                                   | A link that opens the local app on a dataset, a reading and a figure.                                                                                                                                                                                                                                                                       |
| remove_dataset                                                                             | Remove a dataset from the app's dataset list from a script.                                                                                                                                                                                                                                                                                 |
| read_annotations                                                                           | Read what was annotated on a dataset: its trials, fixations or words.                                                                                                                                                                                                                                                                       |
| write_annotations                                                                          | Save annotations on a dataset's trials, fixations or words from a script.                                                                                                                                                                                                                                                                   |
| add_annotations                                                                            | Put the flags and tags of an annotations file on the tables, for a figure to mark or hide the annotated fixations and words.                                                                                                                                                                                                                |
| AnnotationsWriteResult                                                                     | What write_annotations did.                                                                                                                                                                                                                                                                                                                 |
| cache_status                                                                               | Describe the recovery cache a local run keeps, without launching the app.                                                                                                                                                                                                                                                                   |
| clear_cache                                                                                | Delete the recovery cache.                                                                                                                                                                                                                                                                                                                  |
| **Version and updates**                                                                    |                                                                                                                                                                                                                                                                                                                                             |
| version_info                                                                               | Return version and installation details without a network request.                                                                                                                                                                                                                                                                          |
| check_for_updates                                                                          | Check GitHub for a newer release.                                                                                                                                                                                                                                                                                                           |
| **Citation**                                                                               |                                                                                                                                                                                                                                                                                                                                             |
| cite                                                                                       | Return a citation for Scanpath Studio and, optionally, a public corpus.                                                                                                                                                                                                                                                                     |

## Column names

By default, the API keeps your original column names. For example, the sample data uses `IA_ID` for word IDs and `IA_DWELL_TIME` for total fixation duration. Use the names in the returned tables when you select columns or set figure options. Columns the app creates use its standard names.

For consistent names across studies, pass `names="canonical"` to `load_scanpath_data`. The example below uses the default names from the sample files so you can see the EyeLink columns.

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()
print(sps.list_trials(words, fixations).head(3))

columns = ["IA_ID", "IA_LABEL", "IA_FIRST_FIXATION_DURATION", "IA_DWELL_TIME"]
print(words[columns].head(3))
```

```
  participant_id    unique_trial_id
0        l37_273  l37_273_2_1_1_Ele
1        l37_273  l37_273_2_1_2_Ele
2        l37_273  l37_273_2_1_3_Adv
   IA_ID IA_LABEL  IA_FIRST_FIXATION_DURATION  IA_DWELL_TIME
0      1       On                         NaN              0
1      2      the                       153.0            383
2      3    Trail                       119.0            175
```

## Load your data

### load_scanpath_data

```
load_scanpath_data(
    words=None,
    fixations=None,
    *,
    word_schema=None,
    fixation_schema=None,
    trial_screens_manifest=None,
    image_root=None,
    image_pattern=DEFAULT_STIMULUS_IMAGE_PATTERN,
    keep_columns=None,
    eye=None,
    derive=None,
    screen_size=None,
    merge_character_boxes=False,
    missing_codes=None,
    drop_repeated_rows=False,
    encoding=None,
    delimiter=None,
    header=True,
    setup_file=None,
    names=NAMES_SOURCE,
    include_source_cells=False,
    _row_counts=None,
    _schemas=None,
    _derived=None,
)
```

Load and normalize a Words table, a Fixations table, or both.

Columns keep the names your files give them: `CURRENT_FIX_DURATION`, not `duration_ms`. A column Scanpath Studio built, converted, computed or changed keeps its internal name, and `data.column_names` records what every column was called. Every API function takes these frames, and every column option (`color_by=`, the hover fields …) takes either name.

Columns are auto-detected from EyeLink, Gazepoint, Tobii, SMI, Pupil Labs, OGAMA, popEye and snake_case names. Normalization keeps the mapped fields and the recognized optional ones (eye, EyeLink's interest-area measures, linguistic features …) and drops the rest, unless `keep_columns` names them.

Set `include_source_cells=True` to inspect original fixation cells with `data.explain_fixation(participant, trial, order)`. It reports file data rows, parsed values, units and word assignments. Original cells are private columns of that opt-in fixation frame.

- **One table is enough.** Leave out the table a dataset doesn't have: it comes back as an empty frame, and the plots skip that layer.
- **Stimulus-level words.** A Words table without a participant column holds each text's word boxes once, and they are copied onto every trial in the fixations. Each trial is matched by its mapped trial ID, a stored legacy base ID, or its `text_id` (for trial IDs that embed the participant). Trials that match none raise a `data.StimulusJoinWarning` (a `UserWarning`).
- **Fixations missing coordinates** retain each recorded axis. Word boxes can supply missing positions for display when a word ID is available.
- **Text word IDs.** A Word ID column with no numeric IDs (`w1`, `Hello_3`) is read as keys, kept in a `word_key` column (under the column's own name with `names="source"`). Each word's `word_id` is then its position in its text, 1, 2, … in the Words table's row order (the order of the reading that lists the most of the text), one number for every reader, and a fixation's is the number of the word with the same text ID in its trial — exactly the same text, else none. Automatic mode uses numbers when present, leaving nonnumeric cells blank. A manual word order matches all IDs as keys.
- **Bookkeeping columns.** Columns named in `data.INTERNAL_COLUMNS` are the pipeline's own; `data.drop_internal_columns` removes them.

Parameters:

- **`words`** (`TablesLike | None`, default: `None` ) – The Words table, one word box per row: a DataFrame; a .csv, .tsv, .txt, .tab, .parquet, .feather, .xlsx or .xls file, an R data file (.rda, .RData or .rds), or a .zip of them; a glob pattern; or a list of paths. Several files (one per participant and/or text) are concatenated, with each file's stem in a source_file column.
- **`fixations`** (`TablesLike | None`, default: `None` ) – The Fixations table, in any form words takes.
- **`word_schema`** (`dict[str, Any] | None`, default: `None` ) – A mapping from field to column name for the Words table, replacing auto-detection. Start from propose_schema. Set word_order to "@rows" or a position column to use exact Word IDs as labels. Omit it for automatic ordering.
- **`fixation_schema`** (`dict[str, Any] | None`, default: `None` ) – The same for the Fixations table.
- **`trial_screens_manifest`** (`dict[str, Any] | None`, default: `None` ) – A nested parent-trial/parts definition, for datasets whose tables identify screens through arbitrary selector columns. Explicit screen_id / screen_index columns can instead be mapped in each schema.
- **`image_root`** (`str | Path | None`, default: `None` ) – A local folder of stimulus images, one page per trial (or screen). Each row the pattern finds a file for gets it as its image_path; a row without one keeps the image_path it had. show_stimulus_image=True then draws the page under the figure. attach_stimulus_images does the same for frames already loaded.
- **`image_pattern`** (`str`, default: `DEFAULT_STIMULUS_IMAGE_PATTERN` ) – The file to look for under image_root, with {placeholders} naming the rows' canonical columns: "{text_id}.png", "{participant_id}/{trial_id}.png".
- **`keep_columns`** (`Iterable[str] | None`, default: `None` ) – Further columns of your own to carry through under their own names, such as a pupil size or a detection confidence, from whichever table has them, so a figure can color, hover or plot by them. The app's Extra fields to keep; render --keep-columns.
- **`eye`** (`str | None`, default: `None` ) – Keep the fixations of one eye, "L" or "R", of a recording that names each fixation's eye (a binocular EDF, SMI BeGaze's Eye L/R, an EYE_USED column), numbered again 1, 2, … per reading. None or "Both" keeps every eye. The app's Eye trial filter; render --eye.
- **`derive`** (`DeriveLike | None`, default: `None` ) – Columns to make from each file's name (its source_file) before the columns are mapped, for IDs that are only in the file names: the import screen's Extract IDs; render --derive. A regex whose named groups become columns, r"(?P<participant>[^\_]+)_fixations", reads the fixations' and raw gaze's file names, and passes over one it matches none of (with a warning when it matches nothing at all); a rule reads the Words table's only when it names it, as a Words file is often one for every reader. A dict sets more: {"pattern": …} or {"split": "_"} (columns source_file_1, source_file_2, …), with "table" ("words", "fixations" or "raw_gaze"; every table when left out), "column" (another column to read than source_file) and "lower": True (lowercase the values). A list applies its rules in order, each reading the columns made before it. A derived column named like an ID (participant, trial, stimulus, text_id …) fills that ID when the mapping leaves it empty; any derived column can also be named in word_schema / fixation_schema.
- **`screen_size`** (`tuple[int, int] | str | None`, default: `None` ) – The screen, (width, height) in px or "1920x1080", that fixation positions recorded as fractions of the screen (Gazepoint's FPOGX, Pupil Labs' normalized positions) are scaled to, when the mapping gives no screen_size of its own. Left out, 2560 × 1440, and the load warns that it assumed it. Pixel positions are read as they are. The fixations record the screen, so a figure drawn from them is drawn on it. --screen-size on the command line.
- **`merge_character_boxes`** (`bool`, default: `False` ) – Merge a Words table of one box per character, as in Chinese or Japanese, into one box per word: the boxes of each mapped word ID (within its trial, participant, text and screen) become the box around them. The import screen's Merge character boxes into word boxes; render --merge-character-boxes.
- **`missing_codes`** (`Iterable[float] | None`, default: `None` ) – The numbers these files write for "no value", such as \[-99\]: every cell holding one is read as missing. It applies to the number columns alone, never to the text of a word or the ID of a participant, trial, text or screen. A code only one table uses goes in that table's mapping instead, as "missing_codes": [-99] in word_schema or fixation_schema. The load warns when a number column repeats a value that looks like a code. render --missing-code.
- **`drop_repeated_rows`** (`bool`, default: `False` ) – Leave out each row that repeats an earlier one of its table in every column loaded, as when a release holds the same rows twice. Fixations are compared only with a Timestamp or Fixation ID mapped: without one, two real fixations can be equal. Rows stay by default, and the load warns of them. As a table's own setting, "drop_repeated_rows": True in its mapping. render --drop-repeated-rows.
- **`encoding`** (`str | None`, default: `None` ) – The encoding of text files not saved as UTF-8, by the name Python gives it ("cp1255" for Hebrew on Windows). Left out, a file that is not UTF-8 is read as Western European, and the load warns. render --encoding.
- **`delimiter`** (`str | None`, default: `None` ) – What separates the columns of text files, when it is not found: one character, or "space" for any run of spaces. render --delimiter.
- **`header`** (`bool`, default: `True` ) – False when the first row of text files holds data rather than column names. The columns are then column_1, column_2, …, for the mapping to name. render --no-header. These three, too, can be a single table's settings, under the same names in its mapping.
- **`setup_file`** (`SetupFileLike | None`, default: `None` ) – A setup saved with the import screen's Download setup file: its path, or its contents as a dict. It loads the tables as that import did: each table's column mapping (where word_schema / fixation_schema is not given; fields it leaves out are auto-detected), its Extract IDs lines (before derive's rules), its kept fields (with keep_columns, kept from whichever table has them) and its character-box merge, which merge_character_boxes cannot turn off. render --setup-file.
- **`names`** (`str`, default: `NAMES_SOURCE` ) – "source" keeps the dataset's column names; "canonical" returns the internal names, the same for every dataset, for code that works across datasets.

Returns:

- `ScanpathData` – The normalized (words, fixations) frames, as a ScanpathData.

Raises:

- `ValueError` – A required field can't be found. The message names the field, the column names auto-detection looked for, and the columns the table has.
- `ValueError` – image_root does not exist, or image_pattern is absolute or climbs out of it.
- `ValueError` – eye names an eye the fixations do not, or they name none.
- `ValueError` – A derive rule is malformed, or names a table that lacks its column or whose values its pattern matches none of.
- `ValueError` – setup_file is not JSON or holds no saved setup.
- `FileNotFoundError` – setup_file names no file. An OSError.
- `StimulusJoinError` – A stimulus-level Words table shares neither a trial ID nor a text_id with any trial. A ValueError.
- `UnplacedFixationsError` – The fixations have no x/y, and not one of their word IDs names a word: text IDs the Words table does not have, or numbers against a Words table of text IDs. A ValueError.

### ScanpathData

Bases: `tuple[DataFrame, DataFrame]`

The `(words, fixations)` frames `load_scanpath_data` returns, with their names.

It is a tuple, so `words, fixations = load_scanpath_data(…)` unpacks it, and `.words` / `.fixations` name the two frames. `column_names` holds the dataset's own name for every canonical column, per table: `{"words": ColumnNames, "fixations": ColumnNames}`.

With `names="source"` (the default) the frames' columns are the dataset's own names and each frame carries its map, so any API function takes it, sliced, filtered or copied. After a merge that drops frame metadata, pass `column_names=data.column_names` to the figure builder. With `names="canonical"` they are the internal names, the same for every dataset.

#### explain_fixation

```
explain_fixation(participant, trial, order, *, screen=None)
```

Inspect a recorded fixation by its one-based parent trial order.

Load with `include_source_cells=True` to keep original inputs and row numbers. The report describes file records after parsing, with the header excluded.

### propose_schema

```
propose_schema(
    table,
    kind="words",
    *,
    derive=None,
    encoding=None,
    delimiter=None,
    header=True,
)
```

Find the column mapping auto-detection would use for a raw table.

It is the mapping load_scanpath_data infers, so it is the place to start when detection got a field wrong or could not find one: edit the dict and pass it back as `word_schema=` or `fixation_schema=`.

Parameters:

- **`table`** (`TablesLike`) – A raw, not yet normalized table: a DataFrame, a path, a glob or a list of paths, as the loader takes.
- **`kind`** (`str`, default: `'words'` ) – "words", "fixations" or "raw_gaze".
- **`derive`** (`DeriveLike | None`, default: `None` ) – Columns to make from the file names first, as load_scanpath_data's derive makes them, so the mapping can name them.
- **`encoding`** (`str | None`, default: `None` ) – The encoding of text files, as load_scanpath_data takes it. It is part of the mapping returned, as are the two below when given.
- **`delimiter`** (`str | None`, default: `None` ) – What separates the columns of text files.
- **`header`** (`bool`, default: `True` ) – False when the first row of text files holds data.

Returns:

- `dict[str, Any]` – {canonical field: source column}, with None for a field it could not find.

Examples:

```
schema = sps.propose_schema("ia.csv", "words")
schema["trial"] = "TRIAL_LABEL"
words, fixations = sps.load_scanpath_data(
    "ia.csv", "fix.csv", word_schema=schema
)
```

### attach_stimulus_images

```
attach_stimulus_images(
    words,
    fixations,
    image_root,
    image_pattern=DEFAULT_STIMULUS_IMAGE_PATTERN,
)
```

Fill `image_path` from a folder of stimulus images, on frames already loaded.

It is load_scanpath_data's `image_root` / `image_pattern`, for frames that came from somewhere else, such as a corpus loader, which takes no folder. The rules are the same: the placeholders name the rows' canonical columns, and a row the pattern finds no file for keeps the `image_path` it had.

Parameters:

- **`words`** (`DataFrame | None`) – The words frame, or None.
- **`fixations`** (`DataFrame | None`) – The fixations frame, or None.
- **`image_root`** (`str | Path`) – The folder of stimulus images.
- **`image_pattern`** (`str`, default: `DEFAULT_STIMULUS_IMAGE_PATTERN` ) – The file to look for under image_root, as in load_scanpath_data.

Returns:

- `ScanpathData` – New (words, fixations) frames, under the names they came in. The frames passed in are not modified.

Raises:

- `ValueError` – image_root does not exist, or image_pattern is absolute or climbs out of it.

Examples:

```
words, fixations = sps.attach_stimulus_images(
    *sps.load_potec("data/PoTeC", readers=[0], texts=["b0"]),
    "pages/",
    "{text_id}.png",
)
sps.plot_scanpath(words, fixations, show_stimulus_image=True)
```

### load_raw_gaze

```
load_raw_gaze(
    table,
    *,
    raw_gaze_schema=None,
    eye=None,
    derive=None,
    screen_size=None,
    missing_codes=None,
    drop_repeated_rows=False,
    encoding=None,
    delimiter=None,
    header=True,
    setup_file=None,
    names=NAMES_SOURCE,
    _row_counts=None,
    _schemas=None,
    _derived=None,
)
```

Load and normalize a raw, sample-level gaze table, for `raw_gaze=`.

Raw gaze is the third table plot_scanpath can draw, under the fixations: one row per eye-tracker sample, with a participant, a trial, `x` / `y` and usually a timestamp. Optional fields include the tracked eye, pupil area and pupil diameter in the recording's own units. `plot_scanpath` keeps the selected reading's samples. Use `x_field="timestamp_ms", y_field="pupil_area"` to inspect pupil area over time, and `y_field="word_id"` for the word whose box each sample falls in, whatever Word ID the table names. Samples outside every word box are not drawn.

Parameters:

- **`table`** (`TablesLike`) – A DataFrame, path, glob or list of paths, as load_scanpath_data takes. Columns are auto-detected the same way.
- **`raw_gaze_schema`** (`dict[str, Any] | None`, default: `None` ) – A mapping from field to column, replacing auto-detection. Start from propose_schema(table, "raw_gaze").
- **`eye`** (`str | None`, default: `None` ) – Keep the samples of one eye, "L" or "R", as load_scanpath_data's eye keeps fixations. None or "Both" keeps every eye.
- **`derive`** (`DeriveLike | None`, default: `None` ) – Columns to make from the file names, as load_scanpath_data's derive makes them; render --derive. A rule for the words or fixations alone is skipped, so one list serves both loaders.
- **`screen_size`** (`tuple[int, int] | str | None`, default: `None` ) – The screen, (width, height) in px, that positions recorded as fractions of the screen are scaled to, as load_scanpath_data's screen_size scales fixations.
- **`missing_codes`** (`Iterable[float] | None`, default: `None` ) – The numbers the files write for "no value", as load_scanpath_data takes them, like the four below.
- **`drop_repeated_rows`** (`bool`, default: `False` ) – Leave out each sample that repeats an earlier one, when a Timestamp is mapped.
- **`encoding`** (`str | None`, default: `None` ) – The encoding of text files not saved as UTF-8.
- **`delimiter`** (`str | None`, default: `None` ) – What separates the columns of text files, when it is not found.
- **`header`** (`bool`, default: `True` ) – False when the first row of text files holds data.
- **`setup_file`** (`SetupFileLike | None`, default: `None` ) – A setup saved with the import screen's Download setup file, as load_scanpath_data takes it: its Raw gaze mapping (where raw_gaze_schema is not given) and its Extract IDs lines.
- **`names`** (`str`, default: `NAMES_SOURCE` ) – "source" keeps the table's column names; "canonical" returns the internal ones.

Returns:

- `DataFrame` – The normalized samples.

Examples:

```
raw_gaze = sps.load_raw_gaze("gaze_samples.csv")
fig = sps.plot_scanpath(words, fixations, "p1", "t3", raw_gaze=raw_gaze)
```

### choose_eye

```
choose_eye(frame, eye)
```

The rows of one eye, `"L"` or `"R"`, of a loaded fixations or raw gaze table that names each row's eye, its fixations numbered again 1, 2, … per reading.

For a table already loaded, such as one from a corpus loader, which takes no `eye=`; load_scanpath_data's `eye` does the same while loading. The table keeps its column names.

Parameters:

- **`frame`** (`DataFrame`) – Fixations or raw gaze samples, as the loaders return them.
- **`eye`** (`str | None`) – "L" or "R" ("left" / "right" in any case read the same). None or "Both" returns frame as it is, and so does a table that records no such eye, as one table of a dataset can hold an eye the other lacks.

Returns:

- `DataFrame` – The rows of eye.

Raises:

- `ValueError` – eye names no eye.

Examples:

```
words, fixations = sps.load_potec("data/PoTeC", download=True)
fixations = sps.choose_eye(fixations, "R")
```

### load_participant_metadata

```
load_participant_metadata(table, *, id_column=None, participants=None)
```

Load a participant-level metadata table: one row per participant.

Nothing is broadcast onto the words or fixations frames. Use `scanpath_studio.dataio.metadata.project` to attach chosen columns to a per-trial frame, or `.values_for(pid)` for one participant.

Parameters:

- **`table`** (`TablesLike`) – A DataFrame, or a path or glob to a CSV, TSV, Parquet, Excel or R data file, or a list of them, stacked into one table. It holds an ID column plus anything known about each participant (native_language, age, a comprehension score).
- **`id_column`** (`str | None`, default: `None` ) – The participant ID column. Defaults to the first recognized spelling (participant_id, subject, RECORDING_SESSION_LABEL, …).
- **`participants`** (`DataFrame | list[Any] | None`, default: `None` ) – A normalized frame or a list of IDs to validate the join against. The result's .report then names the participants missing from either side.

Returns:

- `ParticipantMetadata` – A ParticipantMetadata: the cleaned frame, a field registry (name, label, grain, dtype, missingness) and the join report.

Examples:

```
words, fixations = sps.load_sample_data()
meta = sps.load_participant_metadata("participants.csv", participants=fixations)
meta.names  # ('native_language', 'age')
```

### load_trial_metadata

```
load_trial_metadata(
    table, *, id_column=None, participant_column=None, trials=None
)
```

Load a trial-level metadata table: one row per trial.

The sibling of load_participant_metadata, one grain down. Nothing is broadcast onto the words or fixations frames.

Trial ID alone applies a row to every reader of that trial. Add participant_column to limit a row to one reader's trial.

Parameters:

- **`table`** (`TablesLike`) – A DataFrame or file(s), as load_participant_metadata takes, stacked into one table. It holds a trial ID column plus anything known about each trial (a list name, a condition, a per-trial comprehension score).
- **`id_column`** (`str | None`, default: `None` ) – The trial ID column. Defaults to the first recognized spelling (trial_id, item_id, TRIAL_INDEX, …).
- **`participant_column`** (`str | None`, default: `None` ) – The participant ID column, to key each row by participant and trial. Left out, rows are keyed by trial ID alone.
- **`trials`** (`DataFrame | None`, default: `None` ) – A normalized fixations or words frame, or any frame with participant_id and trial_id, to validate the join against. The result's .report then names the trials missing from either side.

Returns:

- `TrialMetadata` – A TrialMetadata: the cleaned frame, a field registry and the join report.

Examples:

```
words, fixations = sps.load_sample_data()
meta = sps.load_trial_metadata("readings.csv", trials=fixations)
meta.names  # ('list_name', 'comprehension_score')
```

### load_text_metadata

```
load_text_metadata(table, *, id_column=None, texts=None)
```

Load a text-level metadata table: one row per text.

A text is a stimulus, not something one participant owns, so the table is never keyed by participant. Nothing is broadcast onto the words or fixations frames.

Parameters:

- **`table`** (`TablesLike`) – A DataFrame or file(s), as load_participant_metadata takes, stacked into one table. It holds a text ID column plus anything known about each text (genre, difficulty, a stimulus-level comprehension score).
- **`id_column`** (`str | list[str] | None`, default: `None` ) – The text ID column, or several columns that build a composite ID, as the Text ID mapping can. Defaults to the first recognized spelling (text_id, paragraph_id, stimulus_id, …).
- **`texts`** (`DataFrame | list[Any] | None`, default: `None` ) – A normalized fixations or words frame, or any iterable of text IDs, to validate the join against. The result's .report then names the texts missing from either side.

Returns:

- `TextMetadata` – A TextMetadata: the cleaned frame, a field registry and the join report.

Examples:

```
words, fixations = sps.load_sample_data()
meta = sps.load_text_metadata("texts.csv", texts=words)
meta.names  # ('genre', 'difficulty')
```

## Load the sample data and public datasets

### load_sample_data

```
load_sample_data(*, names=NAMES_SOURCE)
```

Load the sample data, normalized and ready to plot.

Four participants, 36 trials, two readers for each text, every trial with fixations. Each trial has the screens its reader saw (`screen_id`: Title on an article's first paragraph, Question_Preview for the readers who saw the question first, Paragraph, Questions, Answers, Feedback), each with the experiment's stimulus image. One more, QA, is the question and the answers as one screen: the question appeared first and the answers joined it. Its rows are the Questions and Answers rows again, so `combined_screen` is True on them: leave them out of anything that adds screens up. The answers' letters, a) to d), are only in the image, so draw an answer screen with `show_stimulus_image=True, show_text=False`. The frames carry the recording's screen (2560×1440), so `plot_scanpath` draws them on it without a `canvas_size`, as `scanpath-studio render --sample` does. The readings are a subset of OneStop Eye Movements (Berzak et al., 2025), the corpus to cite for them.

The package does not ship the sample data: the first call downloads it (about 13 MB, once; see download_sample_data), so it needs an internet connection.

Parameters:

- **`names`** (`str`, default: `NAMES_SOURCE` ) – "source" for the sample data's own column names, "canonical" for the internal ones (see load_scanpath_data).

Returns:

- `ScanpathData` – The (words, fixations) frames, as a ScanpathData.

Raises:

- `OSError` – The sample data is not downloaded yet and the download failed.

### load_sample_raw_gaze

```
load_sample_raw_gaze(*, names=NAMES_SOURCE)
```

Load recorded EyeLink gaze samples for every reading in the sample data.

The table includes each sample while each screen of a reading was shown, with the screen it belongs to (`part` / `screen_index`), screen x/y in pixels, the tracked eye and pupil area in the tracker's units. Timestamps are milliseconds from trial recording start on the fixation report's clock. Samples with missing positions keep their timestamps; their pupil value is missing too, since the tracker measured nothing.

Like load_sample_data, the first call downloads the sample data.

Parameters:

- **`names`** (`str`, default: `NAMES_SOURCE` ) – "source" or "canonical", as load_sample_data takes.

Returns:

- `DataFrame` – The normalized samples.

Raises:

- `OSError` – The sample data is not downloaded yet and the download failed.

### download_sample_data

```
download_sample_data()
```

Download the sample data unless it is already here; the folder holding it.

The sample data, the subset of OneStop Eye Movements that load_sample_data and load_sample_raw_gaze read, is not shipped in the package. Both download it on first use; call this to fetch it ahead of time, before working offline, say. It downloads one archive (about 13 MB) from Scanpath Studio's GitHub releases, checks it against the size and SHA-256 this version pins, and unpacks it into a folder of its own under the download folder the public datasets use: `SCANPATH_STUDIO_DOWNLOAD_DIR` when set, else `data` under the per-user data folder (`SCANPATH_STUDIO_DATA_HOME`, else `~/.local/share/scanpath-studio`, or `%LOCALAPPDATA%\scanpath-studio` on Windows). Nothing is downloaded when the files are already there, or when the package holds them, as a source checkout does.

Returns:

- `Path` – The folder holding the sample data.

Raises:

- `OSError` – The download failed (no internet connection, say), or it is not the pinned archive.

### load_potec

```
load_potec(
    root, *, readers=None, texts=None, download=False, names="source"
)
```

Load PoTeC as normalized `(words, fixations)` frames, ready to plot.

A participant is a PoTeC reader id, as a string. A trial is one reader's reading of one text, `<reader>_<text>` (`"0_b0"`), and its `text_id` is the text: `b0`–`b5` are biology, `p0`–`p5` physics. The full corpus is 75 participants × 12 texts = 900 trials.

PoTeC's monitor was 1680×1050 (DELL P2210, 60 Hz). Pass that as `canvas_size` to plot_scanpath for true-to-scale rendering.

Parameters:

- **`root`** (`str | Path`) – A clone of the PoTeC repository with its eye-tracking data downloaded, or any folder to download into.
- **`readers`** (`Iterable[Any] | None`, default: `None` ) – Load only these readers ([0, 1]).
- **`texts`** (`Iterable[str] | None`, default: `None` ) – Load only these texts (["b0", "p3"]).
- **`download`** (`bool`, default: `False` ) – Fetch the files the load needs into root on first use, about 17 MB.
- **`names`** (`str`, default: `'source'` ) – "source" for PoTeC's own column names, "canonical" for the internal ones (see api.load_scanpath_data).

Returns:

- **`A`** ( `ScanpathData` ) – class:~scanpath_studio.api.ScanpathData: the normalized
- `ScanpathData` – (words, fixations) frames, with .column_names mapping the
- `ScanpathData` – dataset's own column names.

Examples:

```
import scanpath_studio as sps

words, fixations = sps.load_potec("data/PoTeC", readers=[0], texts=["b0"])
fig = sps.plot_scanpath(words, fixations, "0", "0_b0", canvas_size=(1680, 1050))
```

### load_onestop

```
load_onestop(
    root,
    *,
    regime="ordinary",
    parts=None,
    variant="public",
    download=False,
    names="source",
)
```

Load OneStop as normalized `(words, fixations)` frames, ready to plot.

OneStop's presentation monitor was 2560×1440 px (`ONESTOP_MONITOR` in this module, where the source is cited). Pass that as `canvas_size` to plot_scanpath for true-to-scale rendering. The reports already match the bundled demo's schema, so they load through the same auto-detection as any other data.

Parameters:

- **`root`** (`str | Path`) – A folder holding the OneStop reports, or (public variant only) to download them into.
- **`regime`** (`str`, default: `'ordinary'` ) – "ordinary", "information_seeking", "repeated" or "information_seeking_repeated".
- **`parts`** (`Iterable[str] | None`, default: `None` ) – Any subset of Title, Question_Preview, Paragraph, Questions, Answers, QA and Feedback. Left out, Paragraph.
- **`variant`** (`str`, default: `'public'` ) – "public" for the OSF release, "lacclab" for the lab's local export.
- **`download`** (`bool`, default: `False` ) – Fetch the chosen regime and parts into root on first use. The public reports are large.
- **`names`** (`str`, default: `'source'` ) – "source" for OneStop's own column names, "canonical" for the internal ones (see api.load_scanpath_data).

Returns:

- **`A`** ( `ScanpathData` ) – class:~scanpath_studio.api.ScanpathData: the normalized
- `ScanpathData` – (words, fixations) frames, with .column_names mapping the
- `ScanpathData` – dataset's own column names.

Examples:

```
import scanpath_studio as sps

words, fixations = sps.load_onestop(
    "data/OneStop", regime="ordinary", parts=["Paragraph"], download=True
)
pid, tid = sps.list_trials(words, fixations).iloc[0]  # one reading
fig = sps.plot_scanpath(words, fixations, pid, tid, canvas_size=(2560, 1440))
```

### load_meco

```
load_meco(
    root, *, release=_DEFAULT_RELEASE, download=False, names="source"
)
```

Load a wave of MECO's second-language reading data (MECO L2), ready to plot.

A participant is MECO's `uniform_id` (`"du_10"`), its lab's code and a number. The code is also in the fixations' `lang`. The participants of `en` (wave 1) and `en_uk` (wave 2) are native readers of English, all others read it as a second language. All read the same 12 English texts, `"1"` to `"12"`. A trial is one participant's reading of one, `<participant>-<text>` (`"du_10-1"`).

Fixations are where they were recorded. MECO publishes no positions of its words, so the words table is empty and a figure shows the fixations without the text. The word and line MECO's analysis assigned each fixation to are kept as `ia` and `assigned_line`. The report has no lines for the Beijing lab of wave 2 (`ch_s`).

The screen was 1920×1080 in most labs. Pass that as `canvas_size` to plot_scanpath for true-to-scale rendering. The papers list 1600×1024 for `ru` in wave 1 and, in wave 2, 1600×1024 for `ba`, 1280×1024 for `ge_zu` and `se`, and 1024×768 for `ch_s`. Part of the recorded fixations of `ba`, `se` and `ch_s` lie outside those.

Parameters:

- **`root`** (`str | Path`) – The folder holding MECO's fixation report, or to download it into. Both waves can share it.
- **`release`** (`str`, default: `_DEFAULT_RELEASE` ) – "l2_wave1" or "l2_wave2".
- **`download`** (`bool`, default: `False` ) – Fetch the wave's report on first use, 31 or 37 MB.
- **`names`** (`str`, default: `'source'` ) – "source" for popEye's column names, "canonical" for the internal ones (see api.load_scanpath_data).

Returns:

- **`A`** ( `ScanpathData` ) – class:~scanpath_studio.api.ScanpathData: the normalized
- `ScanpathData` – (words, fixations) frames, with .column_names mapping the
- `ScanpathData` – dataset's own column names. words has no rows.

Examples:

```
import scanpath_studio as sps

words, fixations = sps.load_meco("data/MECO", download=True)
fig = sps.plot_scanpath(
    words, fixations, "du_10", "du_10-1", canvas_size=(1920, 1080)
)
```

## Draw a scanpath

### build_authored_scanpath

```
build_authored_scanpath(text, events=None, **layout_options)
```

Build normalized Words and Fixations frames from a hand-drawn scanpath.

Parameters:

- **`text`** (`str`) – The text to lay out as word boxes. Explicit line breaks are kept.
- **`events`** (`DataFrame | None`, default: `None` ) – The fixations, one row each, with the columns the app's Draw a scanpath table has (fixation_id, order_in_trial, word_id, x, y, duration_ms). Left out, each word gets one fixation at its center.
- **`**layout_options`** (`Any`, default: `{}` ) – Passed to authoring.layout_text (canvas_width, margin, character_width, word_height, line_height, right_to_left, and word_boxes, a {word_id: (x, y, width, height)} of the words with a box of their own).

Returns:

- `tuple[DataFrame, DataFrame]` – The (words, fixations) frames, ready to plot.

### load_authored_scanpath

```
load_authored_scanpath(source)
```

Load every trial in a drawing draft as normalized Words and Fixations.

Use `list_trials(words, fixations)` to see the participant and trial IDs. Pass `participant=` and `trial=` to `plot_scanpath` to draw one reading.

Parameters:

- **`source`** (`str | Path`) – The JSON the app's Download draft (JSON) saves on Draw a scanpath: its path, or its text.

Returns:

- `DataFrame` – The (words, fixations) frames. Each trial's timestamps start at zero.
- `DataFrame` – The optional trial_name and condition columns appear when supplied.

### sample_reading_draft

```
sample_reading_draft(participant_id, trial_id)
```

One Sample data reading's paragraph as a drawing draft.

The draft holds the paragraph in the lines the reader saw and the reader's fixations, as the app's *Draw a scanpath* opens it from **Draw this reading** or **Start from a Sample data reading**. Edit the JSON, then plot it with `load_authored_scanpath`, render it with the CLI's `--authoring`, or open it in the app with **Load a saved draft**. The first call downloads the sample data (see `load_sample_data`). Text and fixations come from OneStop, so cite it when you publish a drawing made from them.

Parameters:

- **`participant_id`** (`str`) – The reader, as in list_trials of load_sample_data.
- **`trial_id`** (`str`) – The trial, with or without the reader's ID in front: l7_183_2_2_5_Ele or 2_2_5_Ele.

Returns:

- `str` – The draft, as the JSON the app's Download draft (JSON) saves.

Raises:

- `ValueError` – The Sample data has no such reading.
- `OSError` – The sample data is not downloaded yet and the download failed.

## Inspect

### list_trials

```
list_trials(words=None, fixations=None, *, raw_gaze=None)
```

List every plottable trial: one row per participant and trial.

Every trial **any** table has, whether the words, the fixations or the raw gaze, appears once. The app's trial picker, `render --list-trials` and the export bundle list the same set. A trial a table lacks plots without that layer: one with words but no fixations draws its text alone, one with fixations but no words its scanpath over no word boxes.

Parameters:

- **`words`** (`DataFrame | None`, default: `None` ) – The words frame, or None when the dataset has none.
- **`fixations`** (`DataFrame | None`, default: `None` ) – The fixations frame, or None. Pass None for both for a dataset recorded as raw gaze alone.
- **`raw_gaze`** (`DataFrame | None`, default: `None` ) – A frame from load_raw_gaze.

Returns:

- `DataFrame` – The participant and trial IDs, sorted by participant, then trial, under the names the frames carry.

### list_screens

```
list_screens(
    words, fixations, participant=None, trial=None, *, raw_gaze=None
)
```

List the ordered screens of multipart data, optionally for one trial.

Screens can come from any of the three tables, including a screen on which the tracker recorded samples and no fixations.

Parameters:

- **`words`** (`DataFrame | None`) – The words frame, or None.
- **`fixations`** (`DataFrame | None`) – The fixations frame, or None.
- **`participant`** (`str | None`, default: `None` ) – Narrow to this participant's trials.
- **`trial`** (`str | None`, default: `None` ) – Narrow to this trial.
- **`raw_gaze`** (`DataFrame | None`, default: `None` ) – A frame from load_raw_gaze.

Returns:

- `DataFrame` – One row per screen, in order; an empty table for single-screen data.

### list_texts

```
list_texts(words, fixations=None, *, raw_gaze=None, screen=None)
```

The Texts table of 🗂️ Data Management, built from the recordings: one row per text, with its readers (*# Participants*), its words (*# Words*), the mean of each word feature over those words (*Mean word length (letters)*, counted from the words, and any feature the words bring, such as *Mean GPT-2 surprisal*) and the text itself.

`screen` keeps one screen of each text, as the table's *Screen* picker does, such as `"passage"` without the question after it; a text without that screen keeps its row, with no words. `fixations` and `raw_gaze` add the texts that only they name and count the readers.

### run_analysis_recipe

```
run_analysis_recipe(
    recipe,
    words,
    fixations=None,
    *,
    raw_gaze=None,
    participant_metadata=None,
    trial_metadata=None,
    text_metadata=None,
    annotations=None,
    column_names=None,
    compared_datasets=None,
)
```

Recreate a corpus overview, text characteristics, per-word cohort profile, measure vs feature table or two-group word profile.

A two-group word profile whose groups came from several datasets (Groups → **Compare with datasets**) needs each other dataset's tables too, under the name the recipe's `compared_datasets` records.

Parameters:

- **`recipe`** (`dict[str, Any] | str | Path`) – The downloaded recipe JSON path or its decoded object.
- **`words`** (`DataFrame`) – Normalized Words table from load_scanpath_data or a corpus loader.
- **`fixations`** (`DataFrame | None`, default: `None` ) – The matching normalized Fixations table, when present.
- **`raw_gaze`** (`DataFrame | None`, default: `None` ) – Normalized samples from load_raw_gaze when the text filter uses their IDs.
- **`participant_metadata`** (`TablesLike | None`, default: `None` ) – The original participant metadata table for a reader filter.
- **`trial_metadata`** (`TablesLike | None`, default: `None` ) – The original trial metadata table for a trial filter.
- **`text_metadata`** (`TablesLike | None`, default: `None` ) – The original text metadata table for a text filter.
- **`annotations`** (`str | Path | None`, default: `None` ) – Path to the dataset's exported annotations JSON for a star or tag filter.
- **`column_names`** (`dict[str, Any] | None`, default: `None` ) – Source column maps when supplying canonical frames.
- **`compared_datasets`** (`Mapping[str, DatasetLike] | None`, default: `None` ) – The other datasets the recipe's groups were drawn from, {name: (words, fixations)}, each as load_scanpath_data or a built-in loader returns it: the whole tables. The page's trial filters apply to words alone; each compared dataset is narrowed by the filters the recipe records for it, as in the app.

Returns:

- `DataFrame` – The published table under the dataset's own output column names.

Raises:

- `ValueError` – Unsupported recipe, missing filter fields, a compared dataset missing or extra, or mismatched result.

Examples:

```
words, fixations = sps.load_sample_data()
table = sps.run_analysis_recipe(
    "difference_profile_tfd.recipe.json",
    words,
    fixations,
    compared_datasets={"My study": sps.load_scanpath_data("ia.csv", "fix.csv")},
)
```

### combine_datasets

```
combine_datasets(datasets)
```

Stack several datasets into one pool to compare, as Corpus Analysis' Groups → **Compare with datasets** stacks them.

Each row gets its dataset's name in a `dataset` column, which groups can split or filter by. The first dataset keeps its participant IDs; the others' read `"<dataset> · <participant>"`, since two studies can reuse IDs for different readers. Text IDs are kept, so a text two datasets share is one text. A reading measure only some of the datasets carry is dropped, so every measure left compares all of them.

Parameters:

- **`datasets`** (`Mapping[str, DatasetLike]`) – {name: (words, fixations)}, each as load_scanpath_data or a built-in loader returns it, the pool's own dataset first. The fixations may be None.

Returns:

- `ScanpathData` – The combined (words, fixations), under the canonical column names.

Raises:

- `ValueError` – No dataset, a blank or repeated name, or a table that is not normalized.

Examples:

```
words, fixations = sps.combine_datasets(
    {
        "Sample data": sps.load_sample_data(),
        "My study": sps.load_scanpath_data("ia.csv", "fix.csv"),
    }
)
words.groupby("dataset")["total_fixation_duration_ms"].mean()
```

## Plot

### figure_from_settings

```
figure_from_settings(
    words,
    fixations,
    settings,
    *,
    raw_gaze=None,
    words_b=None,
    fixations_b=None,
    raw_gaze_b=None,
    setup_b=None,
    words_c=None,
    fixations_c=None,
    raw_gaze_c=None,
    setup_c=None,
    words_d=None,
    fixations_d=None,
    raw_gaze_d=None,
    setup_d=None,
    **overrides,
)
```

Draw the reading saved by Share → Settings file or an export bundle.

Pass the dataset's tables and either a settings filename or its decoded JSON object. The file supplies the reading, screen, fixation windows, view mode and figure options. Keyword overrides take precedence over saved values. For a comparison with another dataset, pass its tables as `words_b` and `fixations_b`. A saved comparison's scanpaths C and D are drawn with their own windows, styles and legend names; one from another dataset takes that dataset's tables as `words_c` / `fixations_c` (`_d` for D), and is left out with a warning without them. `extra_scanpaths` replaces C and D. Pass the raw gaze tables to replay samples from any reading, and `setup_b` / `setup_c` / `setup_d` to state another dataset's screen.

Examples:

```
words, fixations = sps.load_sample_data()
fig = sps.figure_from_settings(words, fixations, "scanpath_studio_settings.json")
```

### plot_scanpath

```
plot_scanpath(
    words=None,
    fixations=None,
    participant=None,
    trial=None,
    *,
    screen=None,
    canvas_size=None,
    base_font_size=16,
    font_family=None,
    raw_gaze=None,
    drift_correction=None,
    drift_connectors=False,
    fixation_index_range=None,
    illustration=False,
    illustration_label="auto",
    title="",
    caption="",
    column_names=None,
    **figure_overrides,
)
```

Build one trial's scanpath figure, by default in the app's Scanpath design.

Every figure option is a keyword (`show_heatmap=True`, `color_by="pass_index"`, `x_field="order_in_trial"`), and figure_options lists them with their defaults. An option naming a column takes either name: frames under the dataset's own column names, as `load_scanpath_data` returns them by default, are read through the map they carry. Use `x_field="@elapsed_seconds"` with `y_field="x"` or `"y"` to draw fixation durations against time since the reading's first recorded onset. Selecting a screen or index window keeps that origin. `y_field="word_id"` charts the word number of fixations and raw gaze samples alike: a fixation is on the word its Word ID names, and a gaze sample, or a fixation without a Word ID, on the word whose box it falls in. `reverse_x_axis=True` / `reverse_y_axis=True` run a chart's axis the other way, such as the first fixation at the top of `y_field="order_in_trial"`; the screen view (`x` by `y`) keeps the stimulus as it was shown.

Parameters:

- **`words`** (`DataFrame | None`, default: `None` ) – A normalized words frame from load_scanpath_data, or None for a dataset recorded as raw gaze alone.
- **`fixations`** (`DataFrame | None`, default: `None` ) – The normalized fixations frame, or None likewise. A categorical color_by gives each label of its column in this whole frame a color, so a category keeps its color in every trial drawn from the same frame.
- **`participant`** (`str | None`, default: `None` ) – The participant ID. It may be left out when the frames hold one trial.
- **`trial`** (`str | None`, default: `None` ) – The trial ID. It may be left out when the frames hold one trial.
- **`screen`** (`str | None`, default: `None` ) – The screen of a multipart trial to draw. Left out, the first recorded screen; coordinate spaces are never concatenated.
- **`canvas_size`** (`tuple[int, int] | None`, default: `None` ) – The monitor size in px, (width, height). Estimated from the data's extent by default; pass the real resolution ((2560, 1440) for OneStop) to keep coordinates true to scale.
- **`base_font_size`** (`int`, default: `16` ) – The base font size in px.
- **`font_family`** (`str | None`, default: `None` ) – The font family. Left out, the font the data declares for its stimulus (OneStop's Lucida Sans Typewriter), else monospace.
- **`raw_gaze`** (`DataFrame | None`, default: `None` ) – Samples from load_raw_gaze, filtered to the trial and drawn as recorded, under the fixations. It can be the only table: with words and fixations None, the trial is looked up in the samples, the canvas is estimated from their extent, and the figure is the samples alone. No fixations are detected from them, so the fixation, saccade and heatmap layers stay empty.
- **`drift_correction`** (`str | None`, default: `None` ) – Experimental. Without SCANPATH_EXPERIMENTAL=1, anything but None or "off" raises ValueError.
- **`drift_connectors`** (`bool`, default: `False` ) – Experimental, with drift_correction.
- **`fixation_index_range`** (`tuple[int, int] | None`, default: `None` ) – (start, end): draw only fixations start to end of the trial, 1-based and both inclusive. The app's Filters & highlights → Fixations → Index range.
- **`illustration`** (`bool`, default: `False` ) – Apply the Illustration design: fixations snapped to their lines, arced saccades, one color for the fixations and one for the saccades, no heatmap or word boxes, and no raw gaze unless the dataset has no fixations. Keywords you pass still win.
- **`illustration_label`** (`str`, default: `'auto'` ) – "auto" labels the figure an illustration when it no longer shows the data as recorded; "show" and "hide" decide it.
- **`title`** (`str`, default: `''` ) – A title band stamped onto the figure without shrinking the plot, like the app's Title & labels. Literal text, not the app's {trial_id}-style pattern, since you know which trial it is.
- **`caption`** (`str`, default: `''` ) – A caption band, likewise.
- **`column_names`** (`dict[str, Any] | None`, default: `None` ) – Pass data.column_names from the original load to restore source headers after a merge drops DataFrame.attrs. For frames loaded with names="canonical", this also lets the options and figure text use the dataset's names.
- **`**figure_overrides`** (`Any`, default: `{}` ) – Any figure option, in place of the app's default. Three take a word of explanation: palette= ("default", "print" or "high-contrast", or the app's names) sets a group of colors at once. A color you pass explicitly wins. show_stimulus_image=True draws the trial's own stimulus page under the scanpath, as the app's Stimulus → Image does: the image_path its rows carry (from load_scanpath_data(image_root=…) or attach_stimulus_images; the sample data ships its pages), at its image_x / image_y. A stimulus_image= you pass wins. fixation_snap_to_line=True moves each fixation up or down onto its text line, keeping its x: its word's line, else the nearest. fixation_snap_position says where, in line heights from the line's middle (default −0.5, its top edge). The saccades' ends move with the markers, and it does nothing with show_fixations=False.

Returns:

- `Figure` – The Plotly figure.

Raises:

- `TypeError` – An unknown keyword. The message names the closest valid ones.
- `ValueError` – A value an enumerated option does not take, or a color_by / highlight_column naming a column the trial's table doesn't have. The message names the closest ones.

Warns:

- `UserWarning` – show_stimulus_image=True on a trial with no readable page (a PNG). The figure draws none.

### animate_scanpath

```
animate_scanpath(
    words=None,
    fixations=None,
    participant=None,
    trial=None,
    *,
    screen=None,
    screen_b=None,
    raw_gaze=None,
    raw_gaze_b=None,
    canvas_size=None,
    base_font_size=16,
    font_family=None,
    compact=None,
    playback_speed=1.0,
    autoplay=True,
    fixation_index_range=None,
    fixation_index_range_b=None,
    illustration_label="auto",
    title="",
    caption="",
    column_names=None,
    trial_b=None,
    dataset_b=None,
    setup=None,
    setup_b=None,
    extra_scanpaths=(),
    **animation_overrides,
)
```

Build the animated replay of one trial's scanpath, or of two to four on one clock.

Save it with save_figure: as interactive HTML, whose page keeps the replay's timing, or as a GIF or MP4, which keep the same timing. `fig.show()` plays it on Plotly's frame queue, which runs slower than the reading did.

The replay takes a subset of plot_scanpath's options (`figure_options("animation")`), and the ones they share default alike, so the replay matches the static figure. Set `show_fixations=False` to replay the saccades alone. Pass timestamped raw gaze to reveal samples alongside fixations or to replay a samples-only recording. Set `highlight_current_word=True` to outline each assigned word during its fixation. Keep the word labels visible. With both dots and lines off the words alone can carry the replay. Set `gaze_spotlight=True` to shade the screen except a circle around the current gaze.

**Two scanpaths.** `trial_b` co-animates a second trial, like the app's Replay + Compare. Both readings are drawn in A's coordinates, so a co-animation is an overlay, and a trial from another dataset has to share A's screen. Name that dataset with `dataset_b` (or give its `setup_b`), and the pair is checked the way compare_scanpaths checks an overlay. B's frames passed without either are taken to be from A's dataset, as `render` passes them for `--compare-participant` / `--compare-trial` alone, and are not checked: two readings of one corpus can span different extents, and inferring a canvas from each would refuse pairs that shared a screen.

**More than two.** `extra_scanpaths` co-animates scanpaths C and D after B, each a CompareScanpath or a `(participant, trial)` pair in A's frames, checked as B is: one with its own frames and a `dataset` or `setup` is held to A's screen. C and D replay their fixations only, never their samples, and one without fixations is left out with a `UserWarning`.

Parameters:

- **`words`** (`DataFrame | None`, default: `None` ) – As in plot_scanpath.
- **`fixations`** (`DataFrame | None`, default: `None` ) – As in plot_scanpath.
- **`participant`** (`str | None`, default: `None` ) – As in plot_scanpath.
- **`trial`** (`str | None`, default: `None` ) – As in plot_scanpath.
- **`raw_gaze`** (`DataFrame | None`, default: `None` ) – Normalized raw gaze samples with timestamps and screen positions. The current point disappears during tracking loss. Set gaze_hold=True to hold it. Set gaze_history="trail" for a moving window (gaze_trail_ms=250), or "all" for full history. Both accept gaze_fade=True to fade earlier points with age.
- **`raw_gaze_b`** (`DataFrame | None`, default: `None` ) – B's samples when B comes from another dataset.
- **`screen`** (`str | None`, default: `None` ) – A's screen of a multipart trial, as in plot_scanpath.
- **`screen_b`** (`str | None`, default: `None` ) – B's screen, looked up in B's own trial. Left out, its first recorded screen.
- **`canvas_size`** (`tuple[int, int] | None`, default: `None` ) – A's monitor size, as in plot_scanpath.
- **`base_font_size`** (`int`, default: `16` ) – The base font size in px.
- **`font_family`** (`str | None`, default: `None` ) – The font family. Left out, the font the data declares for its stimulus (OneStop's Lucida Sans Typewriter), else monospace.
- **`playback_speed`** (`float`, default: `1.0` ) – The replay lasts the reading time divided by this. Any other value than 1 makes the automatic Illustration label say the timing was changed.
- **`compact`** (`bool | None`, default: `None` ) – Build frames on demand in saved HTML and movie exports. The default uses this for trails and full histories when native frames would repeat more than one million sample positions. Use False to request every native Plotly frame for fig.show() or inspection.
- **`autoplay`** (`bool`, default: `True` ) – Start the saved HTML's replay when it opens, at playback_speed. False saves it paused, to start with ▶ Play. A GIF or MP4 always plays from its first frame.
- **`fixation_index_range`** (`tuple[int, int] | None`, default: `None` ) – (start, end): replay only that window of the trial's fixations, 1-based and inclusive. In a co-animation it windows A only, as in the app, where A's slider never cuts B.
- **`fixation_index_range_b`** (`ComparisonWindow | None`, default: `None` ) – B's window, in a co-animation. "all" keeps every fixation.
- **`illustration_label`** (`str`, default: `'auto'` ) – As in plot_scanpath.
- **`title`** (`str`, default: `''` ) – As in plot_scanpath.
- **`caption`** (`str`, default: `''` ) – As in plot_scanpath.
- **`column_names`** (`dict[str, Any] | None`, default: `None` ) – As in plot_scanpath.
- **`trial_b`** (`tuple[str, str] | None`, default: `None` ) – B's (participant, trial). It is looked up in words_b / fixations_b when they are given, else in words / fixations, as compare_scanpaths takes it. An id those frames lack raises. A reading with neither fixations nor timestamped samples to replay leaves A's replay alone, with a UserWarning.
- **`dataset_b`** (`str | None`, default: `None` ) – The name of B's dataset, when it is another one. The pair is then checked as an overlay, and B's participant IDs are prefixed with it, so a hover says which dataset the participant is from.
- **`setup`** (`SetupSnapshot | None`, default: `None` ) – A's experimental_setup.SetupSnapshot, the screen the overlay check reads. A side without one is read off its data: the extent of that one trial, which rarely spans the whole screen, so state both when you know them.
- **`setup_b`** (`SetupSnapshot | None`, default: `None` ) – B's.
- **`extra_scanpaths`** (`Sequence[CompareScanpath | tuple[str, str]]`, default: `()` ) – Scanpaths C and D (at most two), co-animated after B, which they need.
- **`**animation_overrides`** (`Any`, default: `{}` ) – Any figure option the replay takes. Also: words_b / fixations_b: B's frames. Without trial_b they must hold one trial. style_a / style_b: each scanpath's style, with the keys compare_scanpaths takes for markers and saccades (fixation_color, marker_size_range, fixation_opacity, hollow_fixations, saccade_color, saccade_style, saccade_width), so the replay and the static comparison draw each trial alike. A lone replay ignores them. fixation_flags_b: B's own fixation flags. None uses A's fixation_flags, or style_b's when it names some. show_stimulus_image=True draws the trial's own page, as in plot_scanpath. A co-animation draws one page, under the text it draws: B's when compare_stimulus="b", else A's. palette= works here too. Colors it implies that the replay doesn't take are dropped rather than raising, since you named a look, not those keys.

Returns:

- `Figure` – The animated Plotly figure.

Raises:

- `ValueError` – The selected reading has neither visible fixations nor timestamped gaze samples to replay.
- `ValueError` – An option the replay does not take (the message names the valid ones), a style naming saccade_types (the replay has no saccade-class filter), or B frames holding several trials without trial_b.
- `MissingOnsetsError` – Some fixation has no recorded start time and estimate_onsets is off. A ValueError.
- `IncomparableScreensError` – B's dataset has a different canvas from A's. A ValueError.

### compare_scanpaths

```
compare_scanpaths(
    words,
    fixations,
    trial_a,
    trial_b,
    *,
    screen=None,
    screen_b=None,
    words_b=None,
    fixations_b=None,
    dataset_b="Dataset B",
    raw_gaze=None,
    raw_gaze_b=None,
    layout="overlay",
    compare_stimulus="both",
    setup=None,
    setup_b=None,
    canvas_size=None,
    labels=None,
    style_a=None,
    style_b=None,
    extra_scanpaths=(),
    base_font_size=16,
    font_family=None,
    fixation_index_range=None,
    fixation_index_range_b=None,
    drift_correction=None,
    title="",
    caption="",
    illustration_label="auto",
    column_names=None,
    **figure_overrides,
)
```

Build a figure comparing two to four scanpaths: the app's **Compare** mode.

**Multipart trials.** Each scanpath is one screen, never a whole multipart trial: every screen is its own coordinate space, so pooling them would draw saccades across page boundaries. `list_screens()` lists the screens.

**A B without fixations.** B may be any reading `list_trials` lists: one only the words or the raw gaze has is drawn without a scanpath (its word boxes and samples), with a logged warning. Scanpath A needs fixations.

**Two datasets.** `words_b` / `fixations_b` draw B from a *different* dataset. Two datasets can hold the same `(participant_id, trial_id)`, so B's participant IDs are prefixed with `dataset_b` inside the merged frames. Without that, the figure could draw the wrong reading, or rows of both mixed into one. The frames you pass in are not modified; the prefix shows only inside the figure, in B's trace labels and in a `participant_id` hover field.

**Numeric axes.** Set `x_field` and `y_field` to compare index, position, duration or other numeric fields on matching ranges: both readings in one panel for an overlay, or one panel each. `reverse_x_axis` / `reverse_y_axis` run either axis the other way. With `show_saccades` each reading's fixations are joined in reading order. Elapsed seconds start at each full reading's first recorded fixation onset.

**The overlay gate.** An overlay with a screen-position axis (`x` or `y`) needs both readings on screens of the same size, or it raises `ValueError` (the app falls back to side by side). That holds across datasets, and within one when the two screens carry different `canvas_width` / `canvas_height` or `setup_b` states another screen. Pass `layout="side_by_side"` or `"stacked"` to compare readings from different screens; each panel is then drawn to its own. Nothing is rescaled.

**Per-scanpath style.** `style_a` / `style_b` restyle one scanpath with these keys:

| Key                                              | What it sets                                                                                                    | Left out                                         |
| ------------------------------------------------ | --------------------------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| `fixation_color`                                 | Fixation markers and index numbers                                                                              | The scanpath's palette color                     |
| `saccade_color`                                  | Saccade lines                                                                                                   | The scanpath's palette color                     |
| `marker_size_range`                              | Smallest and largest fixation markers                                                                           | The figure's `marker_size_range`                 |
| `fixation_opacity`, `hollow_fixations`           | Its fixation markers                                                                                            | Its default                                      |
| `saccade_style`, `saccade_width`                 | Its saccade lines                                                                                               | Its default                                      |
| `word_box_color`                                 | The outline of that reading's word boxes                                                                        | Its `fixation_color`                             |
| `word_box_fill_color`                            | Their fill                                                                                                      | `word_box_fill_color`                            |
| `word_box_line_opacity`, `word_box_fill_opacity` | Their outline's and fill's opacity, 0–1 (0 hides it)                                                            | `word_box_line_opacity`, `word_box_fill_opacity` |
| `raw_gaze_color`                                 | That reading's raw-gaze samples                                                                                 | Its `fixation_color`                             |
| `heatmap_colorscale`                             | That reading's word-box heatmap color scale, on the range both share; two different scales get a color bar each | `heatmap_colorscale`                             |
| `fixation_flags`, `saccade_types`                | That scanpath's own filters, in place of the figure's                                                           | The figure's                                     |

For a replay of two scanpaths, see animate_scanpath for the supported styles.

**More than two.** `extra_scanpaths` adds scanpaths C and D, each a CompareScanpath or a bare `(participant, trial)` pair from A's dataset. Each is read as B is: its own frames make it another dataset's, it may lack fixations, its style takes the keys above, and an overlay holds its screen to A's too. An overlay splits a word-box heatmap into one strip per reading; a split layout draws one panel each.

Parameters:

- **`words`** (`DataFrame`) – The words frame holding both trials, or A's when words_b is given.
- **`fixations`** (`DataFrame`) – The fixations frame, likewise.
- **`trial_a`** (`tuple[str, str]`) – A's (participant, trial).
- **`trial_b`** (`tuple[str, str]`) – B's (participant, trial).
- **`screen`** (`str | None`, default: `None` ) – A's screen of a multipart trial. Left out, its first recorded screen, as in plot_scanpath.
- **`screen_b`** (`str | None`, default: `None` ) – B's screen, looked up in B's own frames, so it may be a later page or another dataset's.
- **`words_b`** (`DataFrame | None`, default: `None` ) – B's words frame, to draw B from another dataset. A table of B's dataset that is not passed is empty, never A's.
- **`fixations_b`** (`DataFrame | None`, default: `None` ) – B's fixations frame, likewise.
- **`dataset_b`** (`str`, default: `'Dataset B'` ) – The name B's participant IDs are prefixed with.
- **`raw_gaze`** (`DataFrame | None`, default: `None` ) – Samples from load_raw_gaze, drawn under each reading's scanpath in its color. It serves both readings of one dataset; across datasets it is A's. Passing it turns the layer on; show_raw_gaze=False keeps it off.
- **`raw_gaze_b`** (`DataFrame | None`, default: `None` ) – B's samples, across datasets. Alone, they are B's whole dataset: a samples-only recording, drawn without a scanpath.
- **`layout`** (`str`, default: `'overlay'` ) – "overlay", "side_by_side" or "stacked", in any spelling the app's menu or a link takes ("side-by-side", "Side by side").
- **`compare_stimulus`** (`str`, default: `'both'` ) – Whose word boxes and text an overlay draws: "both" (every reading's), or one reading's letter, "a" to "d". Two datasets' boxes coincide only when the text is identical. Split layouts ignore it, since each panel draws its own.
- **`setup`** (`SetupSnapshot | None`, default: `None` ) – A's experimental_setup.SetupSnapshot, the screen the overlay gate reads.
- **`setup_b`** (`SetupSnapshot | None`, default: `None` ) – B's.
- **`canvas_size`** (`tuple[int, int] | None`, default: `None` ) – A's monitor size, when you only have a resolution. Left out with setup, the canvas is read off the data.
- **`labels`** (`Sequence[str] | None`, default: `None` ) – The trace labels, one per scanpath, when not the composed defaults.
- **`style_a`** (`dict[str, Any] | None`, default: `None` ) – A's style, with the keys above.
- **`style_b`** (`dict[str, Any] | None`, default: `None` ) – B's style.
- **`extra_scanpaths`** (`Sequence[CompareScanpath | tuple[str, str]]`, default: `()` ) – Scanpaths C and D (at most two), each a CompareScanpath or a (participant, trial) pair in A's frames.
- **`base_font_size`** (`int`, default: `16` ) – The base font size in px.
- **`font_family`** (`str | None`, default: `None` ) – The font family. Left out, the font the data declares for its stimulus (OneStop's Lucida Sans Typewriter), else monospace.
- **`fixation_index_range`** (`tuple[int, int] | None`, default: `None` ) – (start, end): draw only that window of both scanpaths' fixations.
- **`fixation_index_range_b`** (`ComparisonWindow | None`, default: `None` ) – B's own window, as the app's B slider sets it. Pass "all" to keep every fixation on B when A has a window.
- **`drift_correction`** (`str | None`, default: `None` ) – Experimental, as in plot_scanpath.
- **`illustration_label`** (`str`, default: `'auto'` ) – As in plot_scanpath. An authored reading on either side labels the comparison.
- **`title`** (`str`, default: `''` ) – As in plot_scanpath.
- **`caption`** (`str`, default: `''` ) – As in plot_scanpath.
- **`column_names`** (`dict[str, Any] | None`, default: `None` ) – As in plot_scanpath. A's names, or column_names, name the options and the figure's text; either dataset's frames may come under their own names.
- **`**figure_overrides`** (`Any`, default: `{}` ) – Any figure option a comparison takes (figure_options("comparison")). Some act per scanpath: fixation_flags and saccade_types filter both scanpaths, unless a style gives one its own. stimulus_image is A's page. A split layout draws B's panel over stimulus_image_b (with stimulus_image_size_b / stimulus_image_origin_b), and over nothing without it, never A's, since sharing a dataset says nothing about sharing a page. show_stimulus_image=True takes each reading's own page from its rows: a split layout draws A's and B's, each in its panel, and an overlay the page of the text it draws (B's for compare_stimulus="b", else A's). An image passed explicitly wins.

Returns:

- `Figure` – The Plotly figure.

Raises:

- `ValueError` – fixations is None: a dataset recorded as raw gaze alone has no scanpath to compare.
- `ValueError` – An overlay of two different screens (see the overlay gate), or a screen / screen_b the trial does not have or that names a screen of a single-screen trial.
- `TypeError` – An unknown keyword. The message names the closest valid ones.

### CompareScanpath

```
CompareScanpath(
    trial,
    words=None,
    fixations=None,
    dataset=None,
    screen=None,
    raw_gaze=None,
    setup=None,
    style=None,
    label=None,
    fixation_index_range=None,
    fixation_flags=None,
)
```

A scanpath after B in compare_scanpaths and animate_scanpath: C or D.

Each field reads as B's counterpart does. Without `words`, `fixations` and `raw_gaze` the reading is looked up in A's frames; with any of them it is another dataset's, its participant IDs prefixed with `dataset` inside the figure, and a table of that dataset left out is empty, never A's.

Attributes:

- **`trial`** (`tuple[str, str]`) – The reading's (participant, trial).
- **`words`** (`DataFrame | None`) – Its dataset's words frame, when it is not A's dataset.
- **`fixations`** (`DataFrame | None`) – Its dataset's fixations frame, likewise.
- **`dataset`** (`str | None`) – The name its participant IDs are prefixed with across datasets; "Dataset C" / "Dataset D" when left out.
- **`screen`** (`str | None`) – Its screen of a multipart trial, looked up in its own frames.
- **`raw_gaze`** (`DataFrame | None`) – Its samples, across datasets (one dataset's are raw_gaze). A co-animation does not replay them.
- **`setup`** (`SetupSnapshot | None`) – Its experimental_setup.SetupSnapshot.
- **`style`** (`dict[str, object] | None`) – Its style, with the keys compare_scanpaths lists.
- **`label`** (`str | None`) – Its legend name, when not the default. In compare_scanpaths a name labels gives for its position wins.
- **`fixation_index_range`** (`ComparisonWindow | None`) – Its own (start, end) fixation window. Left out, every fixation is drawn, whatever window A and B have.
- **`fixation_flags`** (`dict[str, object] | None`) – Its own fixation flags in a co-animation.

### render_trial_screens

```
render_trial_screens(
    words,
    fixations,
    participant=None,
    trial=None,
    *,
    animate=False,
    transition_mode="instant",
    screens=None,
    **options,
)
```

Render every screen of one multipart trial, each in its own coordinates.

No saccade is ever drawn across a screen boundary.

Parameters:

- **`words`** (`DataFrame | None`) – The normalized words frame.
- **`fixations`** (`DataFrame | None`) – The normalized fixations frame.
- **`participant`** (`str | None`, default: `None` ) – The participant ID.
- **`trial`** (`str | None`, default: `None` ) – The parent trial's ID.
- **`animate`** (`bool`, default: `False` ) – Build replays with animate_scanpath instead of plot_scanpath's figures.
- **`transition_mode`** (`str`, default: `'instant'` ) – "instant" or "recorded". Each animated figure's layout.meta['transition_after_ms'] records the delay before the next screen: zero for "instant", the observed parent-clock gap for "recorded".
- **`screens`** (`Sequence[str] | None`, default: `None` ) – Only these screen IDs (one may be given as a string), in the trial's order, as the app's Export → Screens does. None renders them all. Each figure's screen_index meta stays the screen's place in the trial.
- **`**options`** (`Any`, default: `{}` ) – Passed to plot_scanpath or animate_scanpath.

Returns:

- `dict[str, Figure]` – {screen_id: figure} in the trial's order, ready to save as per-screen files. A single-screen trial gives {"screen-1": figure}. With animate=True, a screen with no fixations to replay is left out, with a UserWarning naming it.

Raises:

- `ValueError` – A screen ID the trial does not have, screens for a trial with no screens to choose from, a screen named in screens with no fixations to replay, or a replay of a trial no screen of which has any.

### plot_corpus_figure

```
plot_corpus_figure(
    data,
    *,
    kind,
    measure_label="Value",
    series_col="series",
    value_col="value",
    as_percent=False,
    overview_spread="range",
    colors=None,
    canvas_width=1000,
    base_font_size=14,
    font_family=CHART_FONT_FAMILY,
    group_labels=None,
    feature_label="Feature",
    categorical=False,
    feature_line="trend",
    feature_jitter=False,
    highlight_rank=None,
    subject=None,
    spread_label="SD",
    aggregate="mean",
    distribution_kind="violin",
    row_label=None,
    colorscale="Blues",
    stimulus_settings=None,
    height=None,
    chart_title=None,
    x_axis_title=None,
    y_axis_title=None,
    y_axis_title_position="side",
    x_tick_count=None,
    y_tick_count=None,
    x_tick_step=None,
    y_tick_step=None,
    x_tick_suffix=None,
    y_tick_suffix=None,
    x_range=None,
    y_range=None,
    legend=None,
    legend_names_colored=False,
    font_color=None,
    marker_size=None,
    marker_opacity=None,
    trend_line_width=None,
    error_bar_thickness=None,
    error_bar_width=None,
    axis_lines=False,
)
```

Draw a Corpus Analysis chart from a tidy table.

The headless form of Corpus Analysis's figures, in the same colors. The style options are those of the app's :material/grid_on: **Chart layout**, and an analysis recipe's `figure` entry holds this call's keyword arguments (`plot_analysis_recipe`). Each style option left at its default keeps the figure's own choice.

Parameters:

- **`data`** (`DataFrame`) – The tidy table. kind="profile" reads word_id and value_col (and optional lo / hi), "distribution" reads value_col, and "difference" reads word_id and diff. An "overview" reads the group ID in series_col, the mean in value_col, and its observed minimum and maximum in lo and hi or sample SD in sd (neither with overview_spread="none"). It plots the 12 highest means. "ranked" reads the same table and plots every group side by side, from the lowest mean to the highest. "means" reads the group in series_col, its mean in value_col and optionally the length of its error bar to either side in error, and draws one bar per group. "feature" reads each word's feature and its value in value_col (and optional word_text for the hover). A "trend" reads trial_index, value_col and optionally sem. For a group trend, supply one summary row per trial position. To overlay individual lines, add rows with a participant_id and leave that column blank on the summary rows. A single participant or a summary alone can omit the column. A "time" chart reads x in place of trial_index. In the app, Code for this chart supplies the input table for each kind.
- **`kind`** (`str`) – "overview", "ranked", "means", "profile", "distribution", "difference", "feature", "trend", "time", "rates", "readers", "matrix", "stimulus", "density", "landing", "progression" or "bars". A feature chart shows a scatter with a trend line and Pearson r (or a line of means, see feature_line) for a numeric feature or one box per category. A readers chart uses participant_id for each reader's rows and missing IDs for the optional cohort line.
- **`highlight_rank`** (`int | None`, default: `None` ) – The overview row to mark with a diamond, counting from 1 in descending order. Zero leaves room for the app's toolbar with no row selected. A ranked chart marks the same group: 1 is the highest mean, at its right end.
- **`subject`** (`str | None`, default: `None` ) – Text or screen named in a word profile's title.
- **`spread_label`** (`str`, default: `'SD'` ) – Name of the band around a profile, or of a group mean's error bar in its hover label.
- **`aggregate`** (`str`, default: `'mean'` ) – Statistic shown in profiles or group bars.
- **`distribution_kind`** (`str`, default: `'violin'` ) – "violin" or "box".
- **`row_label`** (`str | None`, default: `None` ) – Heading for a word matrix's rows, or what a ranked chart's groups are, such as "Texts".
- **`colorscale`** (`str`, default: `'Blues'` ) – Color scale of a word matrix.
- **`stimulus_settings`** (`Mapping[str, Any] | None`, default: `None` ) – Display settings for a word-box heatmap.
- **`measure_label`** (`str`, default: `'Value'` ) – The measure's label, and the series' name when the table has no series_col.
- **`series_col`** (`str`, default: `'series'` ) – The group ID for an overview, or the column naming each overlaid series.
- **`value_col`** (`str`, default: `'value'` ) – The column holding the values.
- **`as_percent`** (`bool`, default: `False` ) – Display overview proportions as percentages on the axis and in hover labels. Supply values and bounds on the 0–1 scale.
- **`overview_spread`** (`str`, default: `'range'` ) – "range" draws the observed minimum to maximum. "sd" draws mean ± one standard deviation from the sd column. Leave SD blank for a single observation. "none" draws the values alone, such as means without their spread or the number of words in each text.
- **`colors`** (`Sequence[str] | None`, default: `None` ) – The series' colors, in order. Left out, the app's palette.
- **`canvas_width`** (`int`, default: `1000` ) – The figure's width in px.
- **`base_font_size`** (`int`, default: `14` ) – The base font size in px, for tick labels, titles and legend.
- **`font_family`** (`str`, default: `CHART_FONT_FAMILY` ) – The font family, as CSS names it. Left out, the app's own font, Source Sans (the system's sans-serif where it is not installed), not the stimulus font.
- **`group_labels`** (`Sequence[str] | None`, default: `None` ) – A difference's two groups, A then B, as its color bar names them.
- **`feature_label`** (`str`, default: `'Feature'` ) – A measure vs feature chart's feature, as its x axis names it.
- **`categorical`** (`bool`, default: `False` ) – Draw a measure vs feature chart's feature as categories (a box per category) rather than numbers.
- **`feature_line`** (`str`, default: `'trend'` ) – What a numeric feature chart draws over its dots: "trend", a straight trend line with Pearson r; "mean", the mean of the words at each value of a whole-number feature, else in steps of equal width, leaving out a step with fewer than 3 words or 1 in 2,000 of them; or "none".
- **`feature_jitter`** (`bool`, default: `False` ) – Spread the dots of a whole-number feature, such as a number of letters, up to 0.3 to either side, so that they hide each other less. The line and the hover labels keep the recorded values.
- **`height`** (`int | None`, default: `None` ) – The figure's height in px. Left out, the figure's own.
- **`chart_title`** (`str | None`, default: `None` ) – The title above the chart. "" hides it; left out, the figure's own.
- **`x_axis_title`** (`str | None`, default: `None` ) – The x axis's title. "" hides it; left out, the figure's own.
- **`y_axis_title`** (`str | None`, default: `None` ) – The y axis's title. "" hides it; left out, the figure's own.
- **`y_axis_title_position`** (`str`, default: `'side'` ) – "side" draws the y title rotated beside the axis; "above" draws it as one line above the plot, starting over the tick labels.
- **`x_tick_count`** (`int | None`, default: `None` ) – At most this many x ticks.
- **`y_tick_count`** (`int | None`, default: `None` ) – At most this many y ticks.
- **`x_tick_step`** (`float | None`, default: `None` ) – The distance between x ticks, in the axis's units.
- **`y_tick_step`** (`float | None`, default: `None` ) – The distance between y ticks, in the axis's units.
- **`x_tick_suffix`** (`str | None`, default: `None` ) – Text after each x tick label, such as " ms".
- **`y_tick_suffix`** (`str | None`, default: `None` ) – Text after each y tick label.
- **`x_range`** (`Sequence[float] | None`, default: `None` ) – (low, high). On a profile or a difference, the first and last word drawn (by word_id); on an overview or a distribution, the x axis's limits.
- **`y_range`** (`Sequence[float] | None`, default: `None` ) – (low, high), the y axis's limits.
- **`legend`** (`Mapping[str, Any] | str | None`, default: `None` ) – Where the legend goes, as render --legend spells it ("top-right-inside,stacked,14": a position, then an arrangement and a text size in px) or as {"position", "arrangement", "size"}.
- **`legend_names_colored`** (`bool`, default: `False` ) – Draw the legend as each series' name in its own color after a dot, with no line or marker sample.
- **`font_color`** (`str | None`, default: `None` ) – The #rrggbb color of every title, tick label and legend.
- **`marker_size`** (`float | None`, default: `None` ) – The size in px of each dot (an overview's means, a profile's words).
- **`marker_opacity`** (`float | None`, default: `None` ) – The dots' opacity, above 0 and at most 1.
- **`trend_line_width`** (`float | None`, default: `None` ) – The width in px of a feature chart's trend line or line of means, whose dots are three times as wide.
- **`error_bar_thickness`** (`float | None`, default: `None` ) – The line width of an overview's, a ranked chart's or a group mean's error bars, in px.
- **`error_bar_width`** (`float | None`, default: `None` ) – The width in px of the caps on those error bars.
- **`axis_lines`** (`bool`, default: `False` ) – Draw both axes as lines, with their ticks outside.

Returns:

- `Figure` – The figure.

Raises:

- `ValueError` – The table lacks a column its kind reads (the message names it and the columns present), kind is unknown, or a style option has a value it does not take.

### plot_analysis_recipe

```
plot_analysis_recipe(recipe, table)
```

Redraw the chart a Corpus Analysis recipe was saved beside, from its table.

The recipe's `figure` entry holds the chart's kind, colors, fonts and its :material/grid_on: **Chart layout** style, as `plot_corpus_figure`'s keyword arguments, so the figure matches the one on screen. Recipes from the Overview, Text characteristics, a Cohort profile, Measure vs feature, Group means & difference, a Difference word profile and Overlaid word profiles carry one.

Parameters:

- **`recipe`** (`dict[str, Any] | str | Path`) – The downloaded recipe JSON path or its decoded object.
- **`table`** (`DataFrame | str | Path`) – The recipe's table: the CSV downloaded beside it (its path or frame), or what run_analysis_recipe returns.

Returns:

- `Figure` – The figure.

Raises:

- `ValueError` – The recipe has no figure, or its figure has a setting plot_corpus_figure does not take, or the table lacks the figure's columns.

## Figure options

Set layers, colors, sizes and legends with keyword arguments to `plot_scanpath`, `animate_scanpath` or `compare_scanpaths`. The tables below list each option's default and matching CLI `render` flag, under the section names of the app's **Plot controls**. If an option applies to fewer than four views, its row names them, and the first table gathers those options by view. **Single plot** and **Single replay** show one reading. **Compare** displays readings together or in separate panels. **Compare + Replay** replays them together. Both comparison modes accept up to four readings. Use `extra_scanpaths` to add C and D.

For options with a fixed set of values, case, spaces, `-` and `_` are ignored; other values raise a `ValueError`. A `--no-…` flag turns off an option that is on by default.

`figure_options()` returns the keywords a builder accepts and their defaults. `figure_options(choices=True)` also gives each option's accepted values, kind of value, bounds, `render` flags and description.

### figure_options

```
figure_options(kind='static', *, choices=False)
```

List figure options and their default values.

The defaults follow the app's Scanpath design. Some accepted keywords affect only certain views. For example, `fixation_index_font_color` sets the fixation index color for a single scanpath. With two scanpaths, each index takes its scanpath's fixation color. The *Figure options* table lists the views and matching `render` flags.

Parameters:

- **`kind`** (`str`, default: `'static'` ) – "static" for plot_scanpath, "animation" for animate_scanpath (which takes a subset), or "comparison" for compare_scanpaths.
- **`choices`** (`bool`, default: `False` ) – Map each name to a dict describing it instead: "default": the default value. "choices": the tuple of values an enumerated option takes (heatmap_norm: ("Linear", "Log")), or None for a free one. An enumerated option takes any spelling of a choice, ignoring case, spaces, - and \_, so the CLI's "log" and "mark-border" work, and raises ValueError listing them for anything else. "type": the kind of value: "switch", "number", "integer", "color", "choice", "column" (a column's name), "text", "pair" (two numbers), "names" (a list of names), "mapping", "table" or "context" (one the function works out itself; the description says how). "bounds": (low, high) for a number held to a range (an opacity's (0.0, 1.0)), else None. A value outside raises ValueError. "flags": the render flags that set it; empty for none. "description": what it does, in the words of the flag that changes its default, or in the registry's own for an option no flag sets.

Returns:

- `dict[str, Any]` – {name: default}, or {name: details} with choices, sorted by
- `dict[str, Any]` – name.

Raises:

- `ValueError` – An unknown kind.

Examples:

```
{k: v for k, v in sps.figure_options().items() if k.startswith("show_")}
```

### Options for fewer than four views

Every option not listed here changes all four views.

| Views                                        | Options                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| -------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Single plot, Single replay, Compare + Replay | `word_box_color`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Single plot, Single replay                   | `fixation_color`, `fixation_opacity`, `hollow_fixations`, `fixation_index_font_color`, `saccade_color`, `saccade_style`, `saccade_width`, `raw_gaze_color_mode`, `raw_gaze_color`, `show_raw_gaze_legend`, `show_raw_gaze_colorbar`, `raw_gaze_colorbar_orientation`, `raw_gaze_colorbar_length`, `raw_gaze_colorbar_thickness`, `raw_gaze_colorbar_tickangle`, `raw_gaze_colorbar_tickfont_size`                                                                                                                                                                                  |
| Single plot, Compare                         | `saccade_source`, `show_heatmap`, `heatmap_metric`, `heatmap_colorscale`, `heatmap_norm`, `heatmap_color_range`, `heatmap_opacity`, `show_heatmap_colorbar`, `heatmap_colorbar_orientation`, `heatmap_colorbar_length`, `heatmap_colorbar_thickness`, `heatmap_colorbar_tickangle`, `heatmap_colorbar_tickfont_size`, `saccade_types`, `x_field`, `y_field`, `reverse_x_axis`, `reverse_y_axis`, `x_axis_title`, `x_tick_step`, `x_tick_suffix`, `chart_x_range`, `y_axis_title`, `y_axis_title_position`, `y_tick_step`, `y_tick_suffix`, `chart_y_range`, `illustration_reasons` |
| Single replay, Compare + Replay              | `highlight_current_word`, `anim_grid_step_ms`, `anim_max_frames`, `gaze_history`, `gaze_trail_ms`, `gaze_hold`, `gaze_fade`, `grow_fixations`, `fade_fixations`, `grow_start`, `fade_opacity`, `trail_fixations`, `trail_length`, `gaze_spotlight`, `spotlight_size`, `spotlight_shade`, `estimate_onsets`, `fixation_gap_ms`                                                                                                                                                                                                                                                      |
| Compare, Compare + Replay                    | `label_a`, `label_b`, `style_a`, `style_b`, `show_legend`, `compare_stimulus`, `words_b`, `fixations_b`, `fixation_flags_b`                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| Single plot                                  | `fixation_snap_to_line`, `fixation_snap_position`, `saccade_render_mode`, `saccade_color_mode`, `saccade_type_colors`, `selected_words`, `selected_word_style`, `selected_word_color`, `heatmap_style`, `heatmap_sigma_px`, `heatmap_column`, `heatmap_title`, `selected_fixations`, `selected_fixation_symbol`, `selected_fixation_color`, `show_saccade_type_legend`                                                                                                                                                                                                             |
| Compare                                      | `stimulus_image_b`, `stimulus_image_size_b`, `stimulus_image_origin_b`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |

### Fixations

| Option and `render` flag                                                          | Default       | Description                                                                                                                                                                                                                                                                                                                                                     |
| --------------------------------------------------------------------------------- | ------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `show_fixations` `--no-show-fixations` `--show-fixations`                         | `True`        | Draw the fixations.                                                                                                                                                                                                                                                                                                                                             |
| `fixation_color` `--fixation-color`                                               | `'#0072B2'`   | Fixation color when `--color-by` is '(uniform)'. For two scanpaths, set `fixation_color` in `style_a` or `style_b`. *Single plot, Single replay.*                                                                                                                                                                                                               |
| `color_by` `--color-by`                                                           | `'(uniform)'` | Fixations table column to color the fixations by, e.g. duration_ms, or 'line' for each fixation's text line (same as `--color-by-line`). Default: '(uniform)', one color, since marker size already shows duration.                                                                                                                                             |
| `color_by_line` `--no-color-by-line` `--color-by-line`                            | `False`       | Color each fixation by the text line it lands on, with the lines found from the word boxes. Overrides `--color-by`. Same as `--color-by` line.                                                                                                                                                                                                                  |
| `fixation_colorscale` `--fixation-colorscale`                                     | `'Blues'`     | Color scale for `--color-by`, e.g. Viridis.                                                                                                                                                                                                                                                                                                                     |
| `fixation_color_range` `--fixation-color-range`                                   | `None`        | Fix the `--color-by` color scale to LO..HI instead of the trial's range, so several figures share one scale.                                                                                                                                                                                                                                                    |
| `fixation_opacity` `--fixation-opacity`                                           | `0.7`         | Opacity of fixation markers, 0–1. For two scanpaths, set `fixation_opacity` in `style_a` or `style_b`. *Single plot, Single replay.*                                                                                                                                                                                                                            |
| `fixation_symbol` `--fixation-symbol`                                             | `'circle'`    | Fixation marker shape. Unlike color, shape survives a grayscale print. One of `'circle'`, `'square'`, `'diamond'`, `'triangle-up'`, `'cross'`, `'x'`, `'star'`, `'hexagon'`, `'heart'`.                                                                                                                                                                         |
| `hollow_fixations` `--no-hollow-fixations` `--hollow-fixations`                   | `False`       | Draw the fixations as outlines instead of filled markers. For two scanpaths, set `hollow_fixations` in `style_a` or `style_b`. *Single plot, Single replay.*                                                                                                                                                                                                    |
| `fixation_outline_color` `--fixation-outline-color`                               | `'#111111'`   | Color of that outline.                                                                                                                                                                                                                                                                                                                                          |
| `fixation_outline_width` `--fixation-outline-width`                               | `0.5`         | Outline width around each filled fixation marker, 0–5 px; 0 draws none.                                                                                                                                                                                                                                                                                         |
| `marker_size_scale` `--marker-size-scale`                                         | `'sqrt'`      | How duration sets marker size. sqrt, linear and log map `--marker-duration-range` onto `--marker-size-range`, so a duration gets the same size in every trial, comparison and replay. With sqrt, marker area grows with duration. relative stretches each figure from its shortest to its longest fixation. One of `'sqrt'`, `'linear'`, `'log'`, `'relative'`. |
| `marker_size_range` `--marker-size-range`                                         | `(8, 24)`     | Smallest and largest fixation marker size in px, e.g. 4 12. A smaller range suits thumbnails. Each scanpath uses this range unless its style supplies one.                                                                                                                                                                                                      |
| `marker_duration_range` `--marker-duration-range`                                 | `(50, 600)`   | The durations in ms that get the smallest and largest marker. Shorter and longer fixations are clamped to them. Not used by `--marker-size-scale` relative.                                                                                                                                                                                                     |
| `show_fixation_colorbar` `--no-show-fixation-colorbar` `--show-fixation-colorbar` | `True`        | Draw the color bar for numeric fixation colors.                                                                                                                                                                                                                                                                                                                 |
| `fixation_colorbar_orientation` `--fixation-colorbar-orientation`                 | `'Vertical'`  | Fixation color bar: beside the plot (vertical, default) or below it. One of `'Vertical'`, `'Horizontal'`.                                                                                                                                                                                                                                                       |
| `fixation_colorbar_length` `--fixation-colorbar-length`                           | `None`        | Fixation color bar: length as a share of the plot's side, 0.1–1.0.                                                                                                                                                                                                                                                                                              |
| `fixation_colorbar_thickness` `--fixation-colorbar-thickness`                     | `14`          | Fixation color bar: thickness, 4–40 px.                                                                                                                                                                                                                                                                                                                         |
| `fixation_colorbar_tickangle` `--fixation-colorbar-tickangle`                     | `0`           | Fixation color bar: tick-label angle, -90–90.                                                                                                                                                                                                                                                                                                                   |
| `fixation_colorbar_tickfont_size` `--fixation-colorbar-tickfont-size`             | `12`          | Fixation color bar: tick-label size.                                                                                                                                                                                                                                                                                                                            |
| `show_fixation_index` `--no-show-fixation-index` `--show-fixation-index`          | `False`       | Number the fixations in reading order.                                                                                                                                                                                                                                                                                                                          |
| `fixation_index_font_size` `--fixation-index-font-size`                           | `10`          | Size of the fixation index numbers.                                                                                                                                                                                                                                                                                                                             |
| `fixation_index_font_color` `--fixation-index-font-color`                         | `'#111111'`   | Color of the fixation index numbers for a single scanpath. For two scanpaths, set `fixation_color` in `style_a` or `style_b`. *Single plot, Single replay.*                                                                                                                                                                                                     |
| `fixation_index_position` `--fixation-index-position`                             | `'above'`     | Where each fixation index number sits on its fixation. One of `'above'`, `'inside'`, `'below'`.                                                                                                                                                                                                                                                                 |
| `fixation_snap_to_line` `--no-fixation-snap-to-line` `--fixation-snap-to-line`    | `False`       | Move each fixation vertically to its word's line, or the nearest line. The snap position sets its height on that line. *Single plot.*                                                                                                                                                                                                                           |
| `fixation_snap_position` `--fixation-snap-position`                               | `-0.5`        | Where on its line a snapped fixation sits, in line heights from the line's middle: 0 centers it, -0.5 is the top edge, 0.5 the bottom edge. Used with `--snap-fixations`. *Single plot.*                                                                                                                                                                        |

### Saccades

| Option and `render` flag                                                 | Default       | Description                                                                                                                                                                                                                                                                                     |
| ------------------------------------------------------------------------ | ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `show_saccades` `--no-show-saccades` `--show-saccades`                   | `True`        | Draw the saccades.                                                                                                                                                                                                                                                                              |
| `saccade_color` `--saccade-color`                                        | `'#CC79A7'`   | Saccade line and arrow color, as hex or a CSS name. For two scanpaths, set `saccade_color` in `style_a` or `style_b`. *Single plot, Single replay.*                                                                                                                                             |
| `saccade_style` `--saccade-style`                                        | `'solid'`     | Saccade line dash style. One of `'solid'`, `'dash'`, `'dot'`, `'dashdot'`. For two scanpaths, set `saccade_style` in `style_a` or `style_b`. *Single plot, Single replay.*                                                                                                                      |
| `saccade_width` `--saccade-width`                                        | `2.0`         | Saccade line width in px, 0.5–10. For two scanpaths, set `saccade_width` in `style_a` or `style_b`. *Single plot, Single replay.*                                                                                                                                                               |
| `saccade_opacity` `--saccade-opacity`                                    | `1.0`         | Opacity of saccade lines and arrows, 0–1.                                                                                                                                                                                                                                                       |
| `show_saccade_arrows` `--no-show-saccade-arrows` `--show-saccade-arrows` | `False`       | Draw an arrowhead on each saccade.                                                                                                                                                                                                                                                              |
| `saccade_arrow_size` `--saccade-arrow-size`                              | `12.0`        | Size of the `--saccade-arrows` arrowheads, 4–40 px.                                                                                                                                                                                                                                             |
| `saccade_arrow_position` `--saccade-arrow-position`                      | `'Middle'`    | Where the `--saccade-arrows` arrowheads sit: at the middle of each saccade (default), or at its end, touching the fixation it lands on. One of `'Middle'`, `'End'`.                                                                                                                             |
| `saccade_render_mode` `--saccade-render-mode`                            | `'Straight'`  | Draw saccades as straight segments or upward arcs. One of `'Straight'`, `'Arc'`. *Single plot.*                                                                                                                                                                                                 |
| `saccade_source` `--saccade-source`                                      | `'Derived'`   | Draw each saccade between consecutive fixations (Derived, the default), or the tracker's recorded saccades, from their recorded start to end point, when the fixations carry them (Recorded). One of `'Derived'`, `'Recorded'`. *Single plot, Compare.*                                         |
| `saccade_color_mode` `--saccade-color-mode`                              | `'One color'` | Color saccades uniformly, by direction, or by reading type. One of `'One color'`, `'Forward / regression'`, `'By type'`. *Single plot.*                                                                                                                                                         |
| `saccade_type_colors` `--saccade-type-colors`                            | `None`        | Set one saccade type's color, e.g. `--saccade-type-color` regression=#000000. Repeatable. Types: forward, skip, refixation, return_sweep, regression. Implies `--saccade-color-by-type`. With `--saccade-color-by-direction`, it sets the forward and regression colors instead. *Single plot.* |

### Stimulus

| Option and `render` flag                                                 | Default       | Description                                                                                                                                                                                                                                                        |
| ------------------------------------------------------------------------ | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `show_text` `--no-show-text` `--show-text`                               | `True`        | Draw the stimulus text.                                                                                                                                                                                                                                            |
| `redact_text` `--no-redact-text` `--redact-text`                         | `False`       | Replace each word with a rounded block in the text color and hide its text in tooltips. Preserves the text layout while concealing the words (the app's Text → Redact).                                                                                            |
| `line_spacing` `--line-spacing`                                          | `3.0`         | Line spacing, in font sizes: the text's font size is the distance between lines ÷ N.                                                                                                                                                                               |
| `scale_text_to_boxes` `--no-scale-text-to-boxes` `--scale-text-to-boxes` | `True`        | Scale the stimulus text to its recorded word boxes. Turn this off to draw it at the base font size.                                                                                                                                                                |
| `text_color` `--text-color`                                              | `'#000000'`   | Stimulus text color.                                                                                                                                                                                                                                               |
| `font_color` `--font-color`                                              | `'#2a3f5f'`   | Color of the figure's own text: a chart's axis titles and tick labels, legends and color bars.                                                                                                                                                                     |
| `highlight_column` `--highlight-column`                                  | `None`        | Boolean Words table column that marks the words to highlight (e.g. is_in_aspan, OneStop's answer span, or total_skip_flag, the words never fixated; default: none). `--highlight-style` sets how they are drawn.                                                   |
| `highlight_tags` `--highlight-tags`                                      | `None`        | With `--highlight-column` annotation_tags, mark only the words with one of these tags: Target,Review.                                                                                                                                                              |
| `highlight_text_color` `--highlight-text-color`                          | `'#D55E00'`   | Color of the `--highlight-column` words under `--highlight-style` mark-text.                                                                                                                                                                                       |
| `highlight_style` `--highlight-style`                                    | `'Mark text'` | How the `--highlight-column` words are marked: mark-text recolors them, mark-border outlines their boxes, underline underlines each word, none hides the marks. One of `'Mark text'`, `'Mark border'`, `'Underline'`, `'None'`.                                    |
| `highlight_border_color` `--highlight-border-color`                      | `'#000000'`   | Box color under `--highlight-style` mark-border.                                                                                                                                                                                                                   |
| `selected_words` `--selected-words`                                      | `None`        | Mark these words, named by their Word ID: 2,4. *Single plot.*                                                                                                                                                                                                      |
| `selected_word_style` `--selected-word-style`                            | `'Shade box'` | How the `--selected-words` are marked: shade-box tints and outlines their boxes, mark-text recolors them, mark-border outlines their boxes, underline draws a line under them. One of `'Shade box'`, `'Mark text'`, `'Mark border'`, `'Underline'`. *Single plot.* |
| `selected_word_color` `--selected-word-color`                            | `'#FFC400'`   | Color of the `--selected-words`' marks. *Single plot.*                                                                                                                                                                                                             |
| `show_stimulus_image` `--no-show-stimulus-image` `--show-stimulus-image` | `False`       | Draw each trial's stimulus image under the scanpath, from the image_path column of its rows, placed at image_x / image_y. `--image-root` fills that column, and `--sample` ships its images. `--stimulus-image` takes precedence.                                  |
| `stimulus_image` `--stimulus-image`                                      | `None`        | Draw an image (PNG or JPG) under the scanpath as the stimulus. It is sized to the PNG's pixel size, else to the canvas. Use `--stimulus-image-size` and `--stimulus-image-origin` to place a cropped image in fixation coordinates.                                |
| `stimulus_image_size` `--stimulus-image-size`                            | `None`        | Stimulus image size in px, e.g. 1310x991. Use with `--stimulus-image`.                                                                                                                                                                                             |
| `stimulus_image_origin` `--stimulus-image-origin`                        | `None`        | Top-left corner of the stimulus image in screen px, e.g. 305,44. Use with `--stimulus-image` to line a centered crop up with the fixations.                                                                                                                        |
| `stimulus_image_opacity` `--stimulus-image-opacity`                      | `1.0`         | Stimulus image opacity, 0.1–1.0. Lower it so the fixations, saccades and word boxes stand out on a busy image.                                                                                                                                                     |

### Word boxes

| Option and `render` flag                                     | Default     | Description                                                                                                                                       |
| ------------------------------------------------------------ | ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `show_word_boxes` `--no-show-word-boxes` `--show-word-boxes` | `False`     | Draw the word boxes.                                                                                                                              |
| `word_box_color` `--word-box-color`                          | `'#6c757d'` | Word-box outline color. In a comparison, each scanpath's boxes are outlined in its color instead. *Single plot, Single replay, Compare + Replay.* |
| `word_box_line_opacity` `--word-box-line-opacity`            | `1.0`       | Word-box outline opacity, 0–1; 0 draws the fill only. Below 1 the outline color must be #rrggbb, #rgb or rgb(r, g, b).                            |
| `word_box_fill_color` `--word-box-fill-color`                | `'#646464'` | Word-box fill color, drawn at `--word-box-fill-opacity`: #rrggbb, #rgb or rgb(r, g, b).                                                           |
| `word_box_fill_opacity` `--word-box-fill-opacity`            | `0.05`      | Word-box fill opacity, 0–1; 0 draws outlines only.                                                                                                |

### Heatmap

| Option and `render` flag                                                       | Default         | Description                                                                                                                                                                                                |
| ------------------------------------------------------------------------------ | --------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `show_heatmap` `--no-show-heatmap` `--show-heatmap`                            | `False`         | Draw the heatmap. *Single plot, Compare.*                                                                                                                                                                  |
| `heatmap_style` `--heatmap-style`                                              | `'Word boxes'`  | Heatmap style: word-boxes tints each word box, smoothed blurs the fixations. One of `'Word boxes'`, `'Smoothed'`. *Single plot.*                                                                           |
| `heatmap_metric` `--heatmap-metric`                                            | `'duration_ms'` | What the heatmap colors by (the app's Color → By): the fixation duration column, under your file's name or as duration_ms, or counts for the fixation count. Default: duration_ms. *Single plot, Compare.* |
| `heatmap_colorscale` `--heatmap-colorscale`                                    | `'Blues'`       | Heatmap color scale, e.g. Greens. *Single plot, Compare.*                                                                                                                                                  |
| `heatmap_norm` `--heatmap-norm`                                                | `'Linear'`      | Heatmap color scaling: linear (default) or log. Log keeps a few words with long dwell times from washing out the rest. One of `'Linear'`, `'Log'`. *Single plot, Compare.*                                 |
| `heatmap_color_range` `--heatmap-color-range`                                  | `None`          | Fix the heatmap's color scale to LO..HI instead of the trial's range. *Single plot, Compare.*                                                                                                              |
| `heatmap_opacity` `--heatmap-opacity`                                          | `None`          | Heatmap opacity, 0.05–1.0. *Single plot, Compare.*                                                                                                                                                         |
| `heatmap_sigma_px` `--heatmap-sigma-px`                                        | `None`          | Blur of `--heatmap-style` smoothed, as a Gaussian σ in px. *Single plot.*                                                                                                                                  |
| `heatmap_column` `--heatmap-column`                                            | `None`          | With `--heatmap`, for a dataset with no fixations: tint each word box by this numeric Words table column, e.g. gpt2_surprisal, instead of its total fixation duration. *Single plot.*                      |
| `heatmap_title` `--heatmap-title`                                              | `None`          | Color-bar title for `--heatmap-column`. *Single plot.*                                                                                                                                                     |
| `show_heatmap_colorbar` `--no-show-heatmap-colorbar` `--show-heatmap-colorbar` | `True`          | Draw the heatmap color bar. *Single plot, Compare.*                                                                                                                                                        |
| `heatmap_colorbar_orientation` `--heatmap-colorbar-orientation`                | `'Vertical'`    | Heatmap color bar: beside the plot (vertical, default) or below it. One of `'Vertical'`, `'Horizontal'`. *Single plot, Compare.*                                                                           |
| `heatmap_colorbar_length` `--heatmap-colorbar-length`                          | `None`          | Heatmap color bar: length as a share of the plot's side, 0.1–1.0. *Single plot, Compare.*                                                                                                                  |
| `heatmap_colorbar_thickness` `--heatmap-colorbar-thickness`                    | `14`            | Heatmap color bar: thickness, 4–40 px. *Single plot, Compare.*                                                                                                                                             |
| `heatmap_colorbar_tickangle` `--heatmap-colorbar-tickangle`                    | `0`             | Heatmap color bar: tick-label angle, -90–90. *Single plot, Compare.*                                                                                                                                       |
| `heatmap_colorbar_tickfont_size` `--heatmap-colorbar-tickfont-size`            | `12`            | Heatmap color bar: tick-label size. *Single plot, Compare.*                                                                                                                                                |

### Raw gaze

| Option and `render` flag                                                          | Default      | Description                                                                                                                                                                                                                                                                           |
| --------------------------------------------------------------------------------- | ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `show_raw_gaze` `--show-raw-gaze` `--no-show-raw-gaze` `--raw-gaze`               | `False`      | Draw the raw gaze samples supplied with `--raw-gaze` or `--sample-raw-gaze`.                                                                                                                                                                                                          |
| `raw_gaze_color_mode` `--raw-gaze-color-mode`                                     | `'By time'`  | Color raw gaze samples by recorded time (sample order without timestamps), or all in `--raw-gaze-color`. In a comparison, each scanpath's samples are drawn in its color instead. One of `'By time'`, `'One color'`. *Single plot, Single replay.*                                    |
| `raw_gaze_color` `--raw-gaze-color`                                               | `'#888888'`  | Raw gaze sample color for `--raw-gaze-color-mode` one-color, and for samples with neither timestamps nor an order. In a comparison, each scanpath's samples are drawn in its color instead. In Compare, set `raw_gaze_color` in `style_a` or `style_b`. *Single plot, Single replay.* |
| `raw_gaze_marker_size` `--raw-gaze-marker-size`                                   | `4.0`        | Raw gaze sample size, 1–12 px.                                                                                                                                                                                                                                                        |
| `raw_gaze_opacity` `--raw-gaze-opacity`                                           | `0.6`        | Raw gaze sample opacity, 0.1–1.0.                                                                                                                                                                                                                                                     |
| `show_raw_gaze_legend` `--no-show-raw-gaze-legend` `--show-raw-gaze-legend`       | `False`      | Name the raw gaze samples in the legend. *Single plot, Single replay.*                                                                                                                                                                                                                |
| `show_raw_gaze_colorbar` `--no-show-raw-gaze-colorbar` `--show-raw-gaze-colorbar` | `True`       | Draw the color bar of raw gaze samples colored by time. *Single plot, Single replay.*                                                                                                                                                                                                 |
| `raw_gaze_colorbar_orientation` `--raw-gaze-colorbar-orientation`                 | `'Vertical'` | Raw gaze color bar: beside the plot (vertical, default) or below it. One of `'Vertical'`, `'Horizontal'`. *Single plot, Single replay.*                                                                                                                                               |
| `raw_gaze_colorbar_length` `--raw-gaze-colorbar-length`                           | `None`       | Raw gaze color bar: length as a share of the plot's side, 0.1–1.0. *Single plot, Single replay.*                                                                                                                                                                                      |
| `raw_gaze_colorbar_thickness` `--raw-gaze-colorbar-thickness`                     | `14`         | Raw gaze color bar: thickness, 4–40 px. *Single plot, Single replay.*                                                                                                                                                                                                                 |
| `raw_gaze_colorbar_tickangle` `--raw-gaze-colorbar-tickangle`                     | `0`          | Raw gaze color bar: tick-label angle, -90–90. *Single plot, Single replay.*                                                                                                                                                                                                           |
| `raw_gaze_colorbar_tickfont_size` `--raw-gaze-colorbar-tickfont-size`             | `12`         | Raw gaze color bar: tick-label size. *Single plot, Single replay.*                                                                                                                                                                                                                    |

### Filters & highlights

| Option and `render` flag                                | Default                        | Description                                                                                                                                                                                                                                                                                      |
| ------------------------------------------------------- | ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `fixation_flags` `--fixation-flags`                     | `None`                         | Highlight or hide one kind of fixation, like the app's Filters & highlights. Repeatable. SPEC is CATEGORY=MODE[,threshold_ms=N]\[,tags=A                                                                                                                                                         |
| `selected_fixations` `--selected-fixations`             | `None`                         | Mark these fixations, named by their index in the trial: 26,33 marks the 26th and the 33rd. In a trial that repeats an index, 26:2 is the second fixation 26. *Single plot.*                                                                                                                     |
| `selected_fixation_symbol` `--selected-fixation-symbol` | `'circle-open'`                | Shape drawn around the `--selected-fixations`; x and star are drawn on their centers. One of `'x'`, `'circle-open'`, `'diamond-open'`, `'square-open'`, `'star'`, `'triangle-up-open'`, `'triangle-down-open'`. *Single plot.*                                                                   |
| `selected_fixation_color` `--selected-fixation-color`   | `'#FFC400'`                    | Color of the `--selected-fixations`' marks. *Single plot.*                                                                                                                                                                                                                                       |
| `saccade_types` `--saccade-types`                       | `list`, see `figure_options()` | Draw only these saccade types, comma-separated, e.g. `--saccade-types` regression,return_sweep. Types: forward, skip, refixation, return_sweep, regression, other (off the text). A hidden type loses its line and its arrow. Use none to hide every type. Default: all. *Single plot, Compare.* |

### Screen & framing

| Option and `render` flag                                     | Default     | Description                                                                                                         |
| ------------------------------------------------------------ | ----------- | ------------------------------------------------------------------------------------------------------------------- |
| `background_color` `--background-color`                      | `'#ffffff'` | Plot background color.                                                                                              |
| `fit_to_monitor` `--no-fit-to-monitor` `--fit-to-monitor`    | `True`      | Frame the plot on the full screen. Turn this off to crop to the data.                                               |
| `crop_margin` `--crop-margin`                                | `None`      | The margin around the data, in screen px, when cropping to it. Implies `--crop-to-data`.                            |
| `x_range` `--x-range`                                        | `None`      | Show the screen from LEFT to RIGHT px across, instead of the full screen or the crop to the data. Screen axes only. |
| `y_range` `--y-range`                                        | `None`      | Show the screen from TOP to BOTTOM px down, instead of the full screen or the crop to the data. Screen axes only.   |
| `show_plot_frame` `--no-show-plot-frame` `--show-plot-frame` | `True`      | Draw the border around the plot area.                                                                               |
| `plot_frame_color` `--plot-frame-color`                      | `'#000000'` | Color of the border around the plot area.                                                                           |

### Axes

| Option and `render` flag                                                    | Default  | Description                                                                                                                                                                                                                                                                                                                                                                                 |
| --------------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `show_coordinate_grid` `--no-show-coordinate-grid` `--show-coordinate-grid` | `False`  | Draw a grid in screen pixels over the scanpath.                                                                                                                                                                                                                                                                                                                                             |
| `coordinate_grid_spacing` `--coordinate-grid-spacing`                       | `None`   | The grid's major spacing in px. Implies `--coordinate-grid`. Leave it out for an automatic spacing of 1, 2 or 5 × 10ⁿ px.                                                                                                                                                                                                                                                                   |
| `coordinate_grid_font_size` `--coordinate-grid-font-size`                   | `18`     | Size of the coordinate grid's labels, 6–36 px.                                                                                                                                                                                                                                                                                                                                              |
| `x_field` `--x-field`                                                       | `'x'`    | Horizontal axis of the static chart. Choose a numeric fixation field, @elapsed_seconds from the first recorded fixation, or a raw sample field such as timestamp_ms, sample_index, pupil_area or pupil_diameter. word_id places both fixations and raw samples by word number: a raw sample, or a fixation without a Word ID, is on the word whose box it falls in. *Single plot, Compare.* |
| `y_field` `--y-field`                                                       | `'y'`    | Vertical axis of the static chart. Takes the same fields as `--x-field`. *Single plot, Compare.*                                                                                                                                                                                                                                                                                            |
| `reverse_x_axis` `--no-reverse-x-axis` `--reverse-x-axis`                   | `False`  | Reverse the horizontal axis of a static chart. *Single plot, Compare.*                                                                                                                                                                                                                                                                                                                      |
| `reverse_y_axis` `--no-reverse-y-axis` `--reverse-y-axis`                   | `False`  | Reverse the vertical axis of a static chart. *Single plot, Compare.*                                                                                                                                                                                                                                                                                                                        |
| `x_axis_title` `--x-axis-title`                                             | `None`   | The title of a static chart's horizontal axis, instead of its field's name ('' hides it). *Single plot, Compare.*                                                                                                                                                                                                                                                                           |
| `x_tick_step` `--x-tick-step`                                               | `None`   | The distance between two ticks on a static chart's horizontal axis, in the axis's units. *Single plot, Compare.*                                                                                                                                                                                                                                                                            |
| `x_tick_suffix` `--x-tick-suffix`                                           | `''`     | Text after each tick label on a static chart's horizontal axis, e.g. ' s'. *Single plot, Compare.*                                                                                                                                                                                                                                                                                          |
| `chart_x_range` `--chart-x-range`                                           | `None`   | Show a static chart's horizontal axis from LOW to HIGH, in the axis's units, instead of fitting what is drawn. *Single plot, Compare.*                                                                                                                                                                                                                                                      |
| `y_axis_title` `--y-axis-title`                                             | `None`   | The title of a static chart's vertical axis, instead of its field's name ('' hides it). *Single plot, Compare.*                                                                                                                                                                                                                                                                             |
| `y_axis_title_position` `--y-axis-title-position`                           | `'side'` | The title of a static chart's vertical axis: rotated beside the tick labels (side, default) or as one line above the plot (above). One of `'side'`, `'above'`. *Single plot, Compare.*                                                                                                                                                                                                      |
| `y_tick_step` `--y-tick-step`                                               | `None`   | The distance between two ticks on a static chart's vertical axis, in the axis's units. *Single plot, Compare.*                                                                                                                                                                                                                                                                              |
| `y_tick_suffix` `--y-tick-suffix`                                           | `''`     | Text after each tick label on a static chart's vertical axis, e.g. ' s'. *Single plot, Compare.*                                                                                                                                                                                                                                                                                            |
| `chart_y_range` `--chart-y-range`                                           | `None`   | Show a static chart's vertical axis from LOW to HIGH, in the axis's units, instead of fitting what is drawn. *Single plot, Compare.*                                                                                                                                                                                                                                                        |

### Title & labels

| Option and `render` flag                         | Default     | Description                                                                                                                                                     |
| ------------------------------------------------ | ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `illustration_text` `--illustration-text`        | `''`        | The Illustration label's text.                                                                                                                                  |
| `illustration_reasons`                           | `None`      | Why the figure is labeled an illustration. The builder works it out from `illustration_label`. Pass it only to word the label yourself. *Single plot, Compare.* |
| `title_font_size` `--title-font-size`            | `20`        | Size of the title's text, 8–48 px.                                                                                                                              |
| `caption_font_size` `--caption-font-size`        | `13`        | Size of the caption's text, 6–36 px.                                                                                                                            |
| `caption_color` `--caption-color`                | `'#555555'` | Color of the `--caption` text.                                                                                                                                  |
| `show_credit` `--no-show-credit` `--show-credit` | `False`     | Draw a small 'Made with Scanpath Studio' line below the plot.                                                                                                   |

### Hover fields

| Option and `render` flag                          | Default                        | Description                                                  |
| ------------------------------------------------- | ------------------------------ | ------------------------------------------------------------ |
| `word_hover_fields` `--word-hover-fields`         | `list`, see `figure_options()` | Comma-separated word columns to show on hover, in order.     |
| `word_hover_measure` `--word-hover-measure`       | `'total_fixation_duration_ms'` | The reading measure a word's hover shows.                    |
| `fixation_hover_fields` `--fixation-hover-fields` | `list`, see `figure_options()` | Comma-separated fixation columns to show on hover, in order. |

### Legends

| Option and `render` flag                                                                   | Default | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ------------------------------------------------------------------------------------------ | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `legend_layout` `--legend-layout`                                                          | `None`  | Place one legend. Repeatable. SPEC is KIND=POSITION[,ARRANGEMENT][,SIZE]. KIND is compare (Compare (A/B)), saccades (Saccade types), colors (Fixation colors), size-key (Fixation sizes) or highlight (Text highlight). POSITION is auto, or SPOT-outside or SPOT-inside, with SPOT one of top-left, top-center, top-right, left, right, bottom-left, bottom-center, bottom-right. Outside grows the figure, and left and right run down the side. ARRANGEMENT is stacked or side-by-side, and SIZE the text size in px. E.g. `--legend` saccades=right-outside,stacked,14. Each legend's switch still decides whether it is drawn. |
| `show_color_legend` `--no-show-color-legend` `--show-color-legend`                         | `True`  | Draw the legend for categorical fixation colors and highlighted fixations.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| `show_highlight_legend` `--no-show-highlight-legend` `--show-highlight-legend`             | `True`  | Draw the legend naming the highlighted words.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `show_saccade_type_legend` `--no-show-saccade-type-legend` `--show-saccade-type-legend`    | `True`  | Draw the Saccade types legend when saccades are colored by reading type. *Single plot.*                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `show_duration_size_legend` `--no-show-duration-size-legend` `--show-duration-size-legend` | `False` | Draw reference circles labeled in milliseconds for the sqrt, linear or log fixation size scale.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |

### Replay

| Option and `render` flag                                                          | Default     | Description                                                                                                                                                                                                                             |
| --------------------------------------------------------------------------------- | ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `highlight_current_word` `--no-highlight-current-word` `--highlight-current-word` | `False`     | Highlight the word assigned to each fixation during playback. The highlight clears when the fixation ends. *Single replay, Compare + Replay.*                                                                                           |
| `anim_grid_step_ms` `--anim-grid-step-ms`                                         | `None`      | With `--animate`: one frame per MS of reading time. A smaller step is smoother and makes a larger file. *Single replay, Compare + Replay.*                                                                                              |
| `anim_max_frames` `--anim-max-frames`                                             | `None`      | With `--animate`: at most N frames. A trial too long for that many at `--anim-grid-step-ms` gets a wider step. *Single replay, Compare + Replay.*                                                                                       |
| `gaze_history` `--gaze-history`                                                   | `'current'` | Raw gaze during replay: current point, timed trail, or all samples so far. One of `'current'`, `'trail'`, `'all'`. *Single replay, Compare + Replay.*                                                                                   |
| `gaze_trail_ms` `--gaze-trail-ms`                                                 | `250`       | Length of the raw gaze trail in milliseconds of recording time. *Single replay, Compare + Replay.*                                                                                                                                      |
| `gaze_hold` `--no-gaze-hold` `--gaze-hold`                                        | `False`     | Hold the last current gaze point through missing samples. *Single replay, Compare + Replay.*                                                                                                                                            |
| `gaze_fade` `--no-gaze-fade` `--gaze-fade`                                        | `False`     | Fade older raw gaze samples in a trail or full history. *Single replay, Compare + Replay.*                                                                                                                                              |
| `grow_fixations` `--no-grow-fixations` `--grow-fixations`                         | `False`     | With `--animate`: the current fixation starts small and reaches its full size when its duration has passed. *Single replay, Compare + Replay.*                                                                                          |
| `fade_fixations` `--no-fade-fixations` `--fade-fixations`                         | `False`     | With `--animate`: draw the fixations before the current one, their numbers and the saccades faded. *Single replay, Compare + Replay.*                                                                                                   |
| `grow_start` `--grow-start`                                                       | `0.15`      | With `--grow-fixations`: the share of its full size a fixation starts at, 0.05–1. *Single replay, Compare + Replay.*                                                                                                                    |
| `fade_opacity` `--fade-opacity`                                                   | `0.3`       | With `--fade-fixations`: the share of its opacity what has faded keeps, 0–1. *Single replay, Compare + Replay.*                                                                                                                         |
| `trail_fixations` `--no-trail-fixations` `--trail-fixations`                      | `False`     | With `--animate`: keep only the last `--trail-length` fixations before the current one, with their numbers and saccades; older ones disappear. *Single replay, Compare + Replay.*                                                       |
| `trail_length` `--trail-length`                                                   | `3`         | With `--trail-fixations`: how many fixations before the current one stay drawn, 0–100. *Single replay, Compare + Replay.*                                                                                                               |
| `gaze_spotlight` `--no-gaze-spotlight` `--gaze-spotlight`                         | `False`     | With `--animate`: shade the screen except a circle around the current gaze (the raw gaze point with `--raw-gaze`, else the current fixation). *Single replay, Compare + Replay.*                                                        |
| `spotlight_size` `--spotlight-size`                                               | `0.15`      | With `--gaze-spotlight`: the circle's width as a share of the screen's, 0.02–1. *Single replay, Compare + Replay.*                                                                                                                      |
| `spotlight_shade` `--spotlight-shade`                                             | `0.65`      | With `--gaze-spotlight`: how dark the rest of the screen gets, 0–1. *Single replay, Compare + Replay.*                                                                                                                                  |
| `estimate_onsets` `--no-estimate-onsets` `--estimate-onsets`                      | `False`     | With `--animate`: play fixations that have no recorded start time at one estimated from the durations and the recorded start times. Without it, a reading that lacks any start time is not replayed. *Single replay, Compare + Replay.* |
| `fixation_gap_ms` `--fixation-gap-ms`                                             | `0`         | With `--estimate-onsets`: the pause between two fixations when the data has no start times to place them by, 0–1000 ms. Recorded start times stay as they are. *Single replay, Compare + Replay.*                                       |

### Compare

| Option and `render` flag                              | Default        | Description                                                                                                                                                                                                                                                                                                                                                        |
| ----------------------------------------------------- | -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `label_a` `--label-a`                                 | `'Scanpath A'` | Name of scanpath A in the legend and tooltips. Requires a comparison (`--compare-participant`/`--compare-trial`) and `--label-b`. In Python, pass `labels=(a, b)` to `compare_scanpaths`. *Compare, Compare + Replay.*                                                                                                                                             |
| `label_b` `--label-b`                                 | `'Scanpath B'` | Name of scanpath B in the legend and tooltips. Requires `--label-a`. In Python, pass `labels=(a, b)` to `compare_scanpaths`. *Compare, Compare + Replay.*                                                                                                                                                                                                          |
| `style_a` `--style-a`                                 | `None`         | Style for scanpath A, repeatable: KEY=VALUE[,...]. Colors (#RRGGBB): fixation_color, saccade_color, word_box_color (word-box outline; default fixation_color), word_box_fill_color (default `--word-box-fill-color`), raw_gaze_color (default fixation_color). Also heatmap_colorscale (default `--heatmap-colorscale`, on the shared range), saccade_style (solid |
| `style_b` `--style-b`                                 | `None`         | Style for scanpath B, repeatable: KEY=VALUE[,...]. Colors (#RRGGBB): fixation_color, saccade_color, word_box_color (word-box outline; default fixation_color), word_box_fill_color (default `--word-box-fill-color`), raw_gaze_color (default fixation_color). Also heatmap_colorscale (default `--heatmap-colorscale`, on the shared range), saccade_style (solid |
| `show_legend` `--no-show-legend` `--show-legend`      | `True`         | Draw the legend naming scanpaths A and B in a comparison or replay. *Compare, Compare + Replay.*                                                                                                                                                                                                                                                                   |
| `compare_stimulus` `--compare-stimulus`               | `'both'`       | On an overlay, whose word boxes and text to draw. Two datasets' word boxes line up only when the text is the same. A two-scanpath replay shows B's text for 'b' and A's text for 'a' or 'both'. One of `'both'`, `'a'`, `'b'`, `'c'`, `'d'`. *Compare, Compare + Replay.*                                                                                          |
| `words_b`                                             | `None`         | Scanpath B's Words table when it comes from a second dataset. *Compare, Compare + Replay.*                                                                                                                                                                                                                                                                         |
| `fixations_b`                                         | `None`         | Scanpath B's Fixations table when it comes from a second dataset. *Compare, Compare + Replay.*                                                                                                                                                                                                                                                                     |
| `fixation_flags_b` `--fixation-flags-b`               | `None`         | Filters & highlights for scanpath B only. Repeatable. Same SPEC as `--fixation-flag`, e.g. `--compare-fixation-flag` short=hide,threshold_ms=80. Replaces `--fixation-flag` for B. In Python, pass `style_b={'fixation_flags': flags}` to `compare_scanpaths`. *Compare, Compare + Replay.*                                                                        |
| `stimulus_image_b` `--stimulus-image-b`               | `None`         | Scanpath B's stimulus image, for a side-by-side or stacked comparison across two datasets, where each panel draws its image. Sized and placed like `--stimulus-image`. *Compare.*                                                                                                                                                                                  |
| `stimulus_image_size_b` `--stimulus-image-size-b`     | `None`         | Size of `--stimulus-image-b` in px. *Compare.*                                                                                                                                                                                                                                                                                                                     |
| `stimulus_image_origin_b` `--stimulus-image-origin-b` | `None`         | Top-left corner of `--stimulus-image-b` in B's screen px. *Compare.*                                                                                                                                                                                                                                                                                               |

## Reproduce a figure in code

Open **Share → Code → Recreate the figure** for the Python or CLI code that draws the current figure. For imported datasets, replace the placeholder paths with your own before running the code. Outside the app, use `figure_code` in Python or add `--print-code python` to a `render` command to see its Python equivalent. **Open it in the app**, on the same tab, shows the app_link call for the same view as **Share** → **Link**. The call keeps the reading and figure options editable. Its `link_params` dictionary carries additional settings such as the compared readings, their screens and the title pattern.

```
print(
    sps.figure_code(
        participant="l7_183",
        trial="l7_183_2_1_1_Ele",
        show_heatmap=True,
        color_by="duration_ms",
    )
)
```

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()

fig = sps.plot_scanpath(
    words,
    fixations,
    participant='l7_183',
    trial='l7_183_2_1_1_Ele',
    canvas_size=(2560, 1440),
    color_by='duration_ms',
    show_heatmap=True,
)

sps.save_figure(fig, 'scanpath.png')
```

### figure_code

```
figure_code(
    *,
    kind="static",
    source="demo",
    source_options=None,
    participant="",
    trial="",
    screen=None,
    compare=None,
    compare_screen=None,
    compare_layout="overlay",
    compare_stimulus="both",
    compare_dataset="",
    compare_canvas=None,
    compare_labels=None,
    compare_source_options=None,
    compare_extras=(),
    canvas_size=None,
    base_font_size=16,
    font_family=None,
    title="",
    caption="",
    fixation_index_range=None,
    fixation_index_range_b=None,
    illustration_label="auto",
    drift_correction=None,
    drift_connectors=False,
    playback_speed=1.0,
    autoplay=True,
    flavor="python",
    explicit=False,
    output=None,
    **figure_overrides,
)
```

Write the API or CLI code that reproduces a figure.

The headless form of the app's **Share** → **Code**. Give it the arguments you would give plot_scanpath (`kind="static"`), animate_scanpath (`"animation"`) or compare_scanpaths (`"comparison"`), and it returns the snippet that rebuilds that figure. Only the options that differ from figure_options are written, so the snippet stays readable. `code_snippet.ReproductionCode` is the structured form.

Parameters:

- **`kind`** (`str`, default: `'static'` ) – "static", "animation" or "comparison": the builder the snippet calls.
- **`source`** (`str`, default: `'demo'` ) – How the data is loaded: "demo", "synthetic", "files", "potec", "onestop", "meco", "author", "raw_gaze" (a dataset recorded as raw gaze alone, whose samples at source_options["raw_gaze"] are the data), or "unknown" for data a snippet can't name.
- **`source_options`** (`dict[str, Any] | None`, default: `None` ) – That loader's arguments: {"root": …}, {"words": [...], "fixations": [...]} and so on. With show_raw_gaze=True, "raw_gaze" (and an optional "raw_gaze_schema") names the raw-gaze files; the sample data uses its own.
- **`participant`** (`str`, default: `''` ) – The participant ID. Left empty, the snippet renders the first available trial, as render does.
- **`trial`** (`str`, default: `''` ) – The trial ID, likewise.
- **`screen`** (`str | None`, default: `None` ) – A's screen of a multipart trial (screen=, --screen).
- **`compare`** (`tuple[str, str] | None`, default: `None` ) – B's (participant, trial), for a comparison or a co-animation.
- **`compare_screen`** (`str | None`, default: `None` ) – B's screen (screen_b=, --compare-screen).
- **`compare_layout`** (`str`, default: `'overlay'` ) – The comparison's layout, as compare_scanpaths takes it.
- **`compare_stimulus`** (`str`, default: `'both'` ) – Whose stimulus an overlay draws, as compare_scanpaths takes it.
- **`compare_dataset`** (`str`, default: `''` ) – The dataset B was loaded from, when it is a second one. Both forms then load B's own tables (words_b= / fixations_b= / dataset_b=, and --compare-words / --compare-fixations), from compare_source_options, else from the placeholder paths B_WORDS / B_FIXATIONS that you point at its files.
- **`compare_canvas`** (`tuple[int, int] | None`, default: `None` ) – B's screen, (width, height), with compare_dataset: written as setup_b= and --compare-canvas, which a co-animation across datasets needs.
- **`compare_labels`** (`tuple[str, str] | None`, default: `None` ) – The two trace labels, when they are not the composed defaults: labels= and --label-a / --label-b.
- **`compare_source_options`** (`dict[str, Any] | None`, default: `None` ) – How B's tables load when B is a second dataset, as source_options says it for A's files: "words" / "fixations" / "raw_gaze" paths in place of the placeholders, and "word_schema" / "fixation_schema" / "raw_gaze_schema" mappings (--compare-word-schema and its siblings), and "derive", the rules that make columns from B's file names (derive= in its loads, --compare-derive). For a built-in or public dataset, give "source" and its loader's options instead, as for A ({"source": "potec", "root": …}); the command still reads B from tables, so it keeps the placeholders. Without compare_dataset, B is named "Dataset B", as render names it.
- **`compare_extras`** (`Sequence[Mapping[str, Any] | tuple[str, str]]`, default: `()` ) – Scanpaths C and D (at most two), drawn or co-animated after B (extra_scanpaths=, --compare-extra). Each is a (participant, trial) pair, or a dict with that pair under "trial" and any of "screen", "label", "style", "fixation_index_range" and "fixation_flags", as CompareScanpath takes them. For one of another dataset, "dataset" names it, "canvas" is its screen and "source_options" says how its tables load, as compare_dataset, compare_canvas and compare_source_options do for B (repeat B's to take C from B's dataset). A comparison draws one recorded as raw gaze alone unless show_raw_gaze=False; other samples need show_raw_gaze=True.
- **`canvas_size`** (`tuple[int, int] | None`, default: `None` ) – The monitor size. Defaults to the screen render assumes for the source (the sample data's 2560×1440, PoTeC's 1680×1050, …), so both forms draw the same figure.
- **`base_font_size`** (`int`, default: `16` ) – As the builders take it.
- **`font_family`** (`str | None`, default: `None` ) – As the builders take it.
- **`title`** (`str`, default: `''` ) – As the builders take it.
- **`caption`** (`str`, default: `''` ) – As the builders take it.
- **`fixation_index_range`** (`tuple[int, int] | None`, default: `None` ) – As the builders take it.
- **`fixation_index_range_b`** (`ComparisonWindow | None`, default: `None` ) – B's window, with compare, as compare_scanpaths and animate_scanpath take it (--compare-fixation-index-range).
- **`illustration_label`** (`str`, default: `'auto'` ) – As the builders take it.
- **`drift_correction`** (`str | None`, default: `None` ) – Experimental, as in plot_scanpath.
- **`drift_connectors`** (`bool`, default: `False` ) – Experimental, as in plot_scanpath.
- **`playback_speed`** (`float`, default: `1.0` ) – As animate_scanpath takes it.
- **`autoplay`** (`bool`, default: `True` ) – As animate_scanpath takes it.
- **`flavor`** (`str`, default: `'python'` ) – "python", "cli", or "both" (separated by a blank line).
- **`explicit`** (`bool`, default: `False` ) – Write every option at its current value, not only the ones that differ from the defaults.
- **`output`** (`str | None`, default: `None` ) – The file the snippet saves. Defaults to scanpath.html for an animation and to a PNG otherwise.
- **`**figure_overrides`** (`Any`, default: `{}` ) – The figure options, as the builder takes them.

Returns:

- `str` – The snippet. Anything neither form can reproduce (a raw-gaze table with no path to name, an uploaded stimulus image, B's rows from a second corpus) follows as # Note: comments, as the app's ⚠️ captions and the Note: lines render --print-code writes to stderr say it.

Raises:

- `ValueError` – An unknown flavor, a key compare_source_options or one of compare_extras does not take, or compare_extras for a figure that draws no B.
- `TypeError` – An option the builder does not take.

Examples:

```
print(
    sps.figure_code(
        participant="l7_183",
        trial="l7_183_2_1_1_Ele",
        show_heatmap=True,
        flavor="cli",
    )
)
```

For the code that exports many figures at once, see [Export bundles](#export-bundles).

## Save

### save_figure

```
save_figure(
    fig,
    path,
    *,
    scale=None,
    width=None,
    height=None,
    width_mm=None,
    width_in=None,
    dpi=None,
    proof_width_mm=None,
    compact_png=False,
    frame_cap=None,
)
```

Save a figure as HTML, PNG, SVG or PDF, or a replay as GIF or MP4.

The file carries the citation of Scanpath Studio in its metadata — PNG text chunks, an SVG `<metadata>` element, the PDF's document properties, the HTML page's `<head>`, the GIF's comment and the MP4's tags — so a figure found later on its own still says how to cite it (cite prints it). Nothing is drawn.

Parameters:

- **`fig`** (`Figure`) – The figure.
- **`path`** (`str | Path`) – The file to write: .html (interactive), .png, .svg or .pdf (static), or .gif or .mp4 for a replay from animate_scanpath. All but HTML render through Kaleido; see the export FAQ for its setup. Use .publication.json for an editable recipe or .publication.html for the offline figure editor.
- **`scale`** (`float | None`, default: `None` ) – The size of the file against the figure's own: 2 for a static image and 1 (the on-screen size) for a GIF or MP4 unless given. Beside width or height it multiplies them, and is 1 unless given.
- **`width`** (`int | None`, default: `None` ) – The image width in px. The whole figure is enlarged or shrunk to it, text, markers and lines included: width=2560, height=1440 draws a 2560 x 1440 screen at its own size, if the figure has no title or caption around it. The height follows the figure's shape unless given. Ignored for .html; a GIF or MP4 refuses it, keeping the replay's own size.
- **`height`** (`int | None`, default: `None` ) – The image height in px, likewise. A width and height of another shape than the figure's leave room around a scanpath, and stretch a chart's axes.
- **`width_mm`** (`float | None`, default: `None` ) – A PNG's print width in mm, as the app's Export → Current figure sets it: 180 mm at 600 dpi is a 4,252 px wide PNG, its height following the figure's aspect, with the dpi written into the file. It replaces width, height and scale, which are refused beside it.
- **`width_in`** (`float | None`, default: `None` ) – The same in inches.
- **`dpi`** (`int | None`, default: `None` ) – The resolution for width_mm / width_in. Default 300.
- **`proof_width_mm`** (`float | None`, default: `None` ) – Total manuscript width of a split comparison SVG, as in save_panel_proof.
- **`compact_png`** (`bool`, default: `False` ) – Compress the PNG losslessly, as the app's Export bundle does under Smaller PNG files: the same pixels and metadata in a smaller file, for a little more time. Only for .png.
- **`frame_cap`** (`int | None`, default: `None` ) – Render a GIF or MP4 from at most this many images, as the app's Export → Current figure Frame cap does; the clip lasts as long.

Returns:

- `Path` – The path written.

### Publication figures

Use `fig` from the first example or another Plotly figure. Save the editable figure as `.json` to reopen it in the app or as `.html` for an offline editor. Other supported extensions render the artwork. The SVG export below requires Chrome, Chromium or Edge.

```
recipe = sps.publication_figure(fig, name="Figure 2")
sps.save_publication(recipe, "figure-2.json")
sps.save_publication(recipe, "figure-2.svg")
```

### publication_figure

```
publication_figure(
    figures, *, name="Untitled figure", width_mm=170, layout="stack"
)
```

Prepare one Plotly figure to edit and export.

Use the returned recipe with save_publication or open its JSON in Prepare figure. The recipe includes the plotted data and embedded images.

### save_publication

```
save_publication(recipe, path)
```

Save an editable publication project or its physical-size SVG, PDF, PNG, TIFF or MP4.

### save_panel_proof

```
save_panel_proof(fig, path, *, width_mm)
```

Save a split comparison as an SVG with its manuscript width in millimetres.

Both readings must have matching screen dimensions. The panel order, letters, shared scales, legends and relative size of the stimulus come from `compare_scanpaths`.

### save_figure_layers

```
save_figure_layers(
    fig,
    directory,
    *,
    fmt="svg",
    scale=None,
    width=None,
    height=None,
    width_mm=None,
    width_in=None,
    dpi=None,
    compact_png=False,
)
```

Save a scanpath figure as one file per layer, for editing.

Each *visible* layer (stimulus image, heatmap, word boxes, labels, raw gaze, saccades, fixations, frame) is the full figure with only that layer's elements, on a transparent background, at the same size and axis ranges. The files line up when stacked in Illustrator or Inkscape, in that order from the bottom. The app's Export bundle writes the same files under *Layers as separate files*. A successful revision replaces this format's previous exported layers. An inventory in the directory identifies the owned files.

Parameters:

- **`fig`** (`Figure`) – A scanpath figure.
- **`directory`** (`str | Path`) – The folder to write <layer>.<fmt> into.
- **`fmt`** (`str`, default: `'svg'` ) – svg, pdf, png or html. svg and pdf are vector and the best to edit.
- **`scale`** (`float | None`, default: `None` ) – Passed to save_figure.
- **`width`** (`int | None`, default: `None` ) – Passed to save_figure.
- **`height`** (`int | None`, default: `None` ) – Passed to save_figure.
- **`width_mm`** (`float | None`, default: `None` ) – PNG print width in millimetres.
- **`width_in`** (`float | None`, default: `None` ) – PNG print width in inches.
- **`dpi`** (`int | None`, default: `None` ) – Resolution for the print width, shared by every layer.
- **`compact_png`** (`bool`, default: `False` ) – Compress each PNG layer losslessly, as save_figure does. Only for png.

Returns:

- `dict[str, Path]` – {layer: Path} for each file written.

### Export bundles

Use `export_bundle` to save figures, replay videos and tables in one ZIP, as in **Export → Export bundle**. In `ExportOptions`, choose the files and set `scope` to `AllTrials`, `OneTrial`, `OneParticipant` or `OneText`. To list specific participant and trial ID pairs, use `SomeTrials`.

The example exports HTML figures and fixation tables for one participant. For a public corpus, set `dataset_name` to its name in the app so the bundle includes the corpus citation in `README.md` and `CITATION.bib`.

```
words, fixations = sps.load_sample_data()
sps.export_bundle(
    words,
    fixations,
    "bundle.zip",
    options=sps.ExportOptions(
        include_png=False,
        include_svg=False,
        include_html=True,
        include_fixations=True,
        scope=sps.OneParticipant("l7_183"),
        dataset_name="Sample data",
    ),
)
```

For a video of each trial's replay, set `include_mp4` or `include_gif`. The playback options of animate_scanpath, such as `playback_speed` and `trail_fixations`, then apply to the videos:

```
sps.export_bundle(
    words,
    fixations,
    "videos.zip",
    options=sps.ExportOptions(
        include_png=False,
        include_svg=False,
        include_mp4=True,
        video_frame_cap=250,
        scope=sps.OneParticipant("l7_183"),
        screens=("Paragraph",),
    ),
    playback_speed=2,
)
```

The app writes this code for you: set the figure and the bundle there, then copy **Code for this bundle** from the Export bundle panel. `bundle_code` writes the same code without the app, and `scanpath-studio export --print-code` prints it for an `export` command you already have.

```
print(
    sps.bundle_code(
        options=sps.ExportOptions(
            include_fixations=True,
            scope=sps.OneParticipant("l7_183"),
            screens=("Paragraph",),
        ),
        show_heatmap=True,
    )
)
```

```
import scanpath_studio as sps

words, fixations = sps.load_sample_data()

sps.export_bundle(
    words,
    fixations,
    'scanpath_export.zip',
    options=sps.ExportOptions(
        include_fixations=True,
        dataset_name='Sample data',
        scope=sps.OneParticipant('l7_183'),
        screens=('Paragraph',),
    ),
    show_heatmap=True,
)
```

### export_bundle

```
export_bundle(
    words,
    fixations,
    path,
    *,
    options=None,
    raw_gaze=None,
    canvas_size=None,
    base_font_size=16,
    font_family=None,
    metadata=(),
    annotations=None,
    column_names=None,
    illustration=False,
    illustration_label="auto",
    playback_speed=1.0,
    **figure_overrides,
)
```

Write many trials' figures, replay videos and tables into one ZIP, as the app's Export bundle.

The bundle is the one the app's :material/file_export: **Export** → **Export bundle** builds from the same data and choices: a figure per trial (and per screen of a multipart trial) in each chosen format, a video of each trial's replay as MP4 or GIF when asked, the chosen tables, each figure's settings file, `index.csv` listing every file, `README.md`, `CITATION.bib` and, for CSV tables, `columns.json` and `read_csv.R`. A figure or video that fails is listed in `index.csv` and the rest of the bundle is still written.

Parameters:

- **`words`** (`DataFrame | None`) – A normalized words frame from load_scanpath_data, or None for a dataset recorded as raw gaze alone.
- **`fixations`** (`DataFrame | None`) – The normalized fixations frame, or None likewise.
- **`path`** (`str | Path`) – The .zip file to write. An existing file is replaced only once the new bundle is complete.
- **`options`** (`ExportOptions | None`, default: `None` ) – What goes in, as an ExportOptions: the figure formats, tables, file names, trials and screens. Left out, a PNG and an SVG of every trial's figure and its settings file.
- **`raw_gaze`** (`DataFrame | None`, default: `None` ) – Samples from load_raw_gaze, drawn under each trial's fixations and written as a table when options.include_raw_gaze.
- **`canvas_size`** (`tuple[int, int] | None`, default: `None` ) – The monitor size in px, (width, height), as in plot_scanpath. A screen that records its own size keeps it.
- **`base_font_size`** (`int`, default: `16` ) – The base font size in px.
- **`font_family`** (`str | None`, default: `None` ) – The font family. Left out, the font the data declares, else monospace.
- **`metadata`** (`Iterable[MetadataTable]`, default: `()` ) – Tables from load_participant_metadata, load_trial_metadata and load_text_metadata, one per kind. Each is written under metadata/ (narrowed by options.metadata_fields and its siblings), and their fields can be named in the file and title patterns, as {trials.condition}.
- **`annotations`** (`DataFrame | list[dict[str, Any]] | dict[str, Any] | str | Path | None`, default: `None` ) – Stars, tags and notes to write as annotations.json, in any form write_annotations takes. Passing annotations includes them when options is omitted. With explicit options, set include_annotations=True to write the exported trials' annotations. The figures mark the flagged and tagged items by them either way (fixation_flags, highlight_column).
- **`column_names`** (`dict[str, Any] | None`, default: `None` ) – The column map for frames loaded with names="canonical", as in plot_scanpath. The tables are written under the dataset's own column names either way.
- **`illustration`** (`bool`, default: `False` ) – Apply the Illustration design, as in plot_scanpath.
- **`illustration_label`** (`str`, default: `'auto'` ) – "auto", "show" or "hide", as in plot_scanpath.
- **`playback_speed`** (`float`, default: `1.0` ) – The videos' speed, as in animate_scanpath: 2 plays each trial twice as fast as it was read.
- **`**figure_overrides`** (`Any`, default: `{}` ) – Any figure option, as plot_scanpath takes it, for every figure in the bundle, except connector_y and show_connectors, which describe one reading's fixations. With options.include_mp4 or include_gif, also the options of animate_scanpath that change one scanpath's replay, such as trail_fixations. estimate_onsets=True makes videos of trials whose fixations have no recorded start times, and index.csv notes each of them.

Returns:

- `Path` – The path written.

Raises:

- `TypeError` – An unknown keyword, or an options.scope that is none of the five.
- `ValueError` – Options the app's panel would not offer or the data can't satisfy: a bundle with nothing in it, a scale, resolution or print width out of range, a file name pattern that names no trial field, a scope or screen no trial matches, a metadata field its table lacks, options.include_annotations without annotations, or the computed measures while they are experimental.

Warns:

- `UserWarning` – Some files failed to render. index.csv in the bundle lists them with the reason; videos and PNG, SVG and PDF figures need Chrome, Chromium or Edge (see the export FAQ).

Examples:

```
words, fixations = sps.load_sample_data()
sps.export_bundle(
    words,
    fixations,
    "bundle.zip",
    options=sps.ExportOptions(
        include_png=False,
        include_html=True,
        include_fixations=True,
        scope=sps.OneParticipant("l7_183"),
        screens=("Paragraph",),
        dataset_name="Sample data",
    ),
    show_heatmap=True,
)
```

### bundle_code

```
bundle_code(
    *,
    source="demo",
    source_options=None,
    options=None,
    canvas_size=None,
    base_font_size=16,
    font_family=None,
    metadata=None,
    annotations=None,
    illustration=False,
    illustration_label="auto",
    playback_speed=1.0,
    flavor="python",
    explicit=False,
    output="scanpath_export.zip",
    **figure_overrides,
)
```

Write the API or CLI code that exports many trials' figures and videos.

The headless form of **Code for this bundle** in the app's :material/file_export: **Export** → **Export bundle**, and figure_code for more than one figure. It returns the code of an export_bundle call, or of the `scanpath-studio export` command, with the choices that differ from the defaults.

Parameters:

- **`source`** (`str`, default: `'demo'` ) – How the data is loaded, as figure_code takes it.
- **`source_options`** (`dict[str, Any] | None`, default: `None` ) – That loader's arguments, likewise.
- **`options`** (`ExportOptions | None`, default: `None` ) – What goes in the bundle, as export_bundle takes it.
- **`canvas_size`** (`tuple[int, int] | None`, default: `None` ) – As export_bundle takes it.
- **`base_font_size`** (`int`, default: `16` ) – As export_bundle takes it.
- **`font_family`** (`str | None`, default: `None` ) – As export_bundle takes it.
- **`metadata`** (`Mapping[str, str | Path] | None`, default: `None` ) – The metadata tables' files, by kind: {"participant": path, "trial": path, "text": path}.
- **`annotations`** (`str | Path | None`, default: `None` ) – The annotations file, as export_bundle takes it.
- **`illustration`** (`bool`, default: `False` ) – As export_bundle takes it.
- **`illustration_label`** (`str`, default: `'auto'` ) – As export_bundle takes it.
- **`playback_speed`** (`float`, default: `1.0` ) – As export_bundle takes it.
- **`flavor`** (`str`, default: `'python'` ) – "python", "cli", or "both" (separated by a blank line).
- **`explicit`** (`bool`, default: `False` ) – Write every option at its current value, not only the ones that differ from the defaults.
- **`output`** (`str`, default: `'scanpath_export.zip'` ) – The ZIP the code writes.
- **`**figure_overrides`** (`Any`, default: `{}` ) – The figure options, as export_bundle takes them. show_raw_gaze=True loads and draws the raw gaze, as it does unasked for source="raw_gaze".

Returns:

- `str` – The code. What it can't name or do follows as # Note: comments.

Raises:

- `TypeError` – An option export_bundle does not take.
- `ValueError` – An unknown flavor or kind of metadata, or options that export_bundle refuses.

Examples:

```
print(
    sps.bundle_code(
        options=sps.ExportOptions(scope=sps.OneParticipant("l7_183")),
        show_heatmap=True,
    )
)
```

### ExportOptions

```
ExportOptions(
    include_png=True,
    include_svg=True,
    include_pdf=False,
    include_html=False,
    include_plot_config=True,
    include_annotations=False,
    include_fixations=False,
    include_raw_gaze=False,
    include_measures=False,
    include_analysis_family=False,
    combine_trials=False,
    separable_layers=False,
    table_format="csv",
    png_scale=2,
    path_pattern=DEFAULT_PATH_PATTERN,
    title_pattern="",
    caption_pattern="",
    dataset_name="",
    metadata_fields=None,
    trial_metadata_fields=None,
    text_metadata_fields=None,
    html_self_contained=False,
    scope=AllTrials(),
    screens=None,
    compact_png=False,
    width_mm=None,
    dpi=DEFAULT_PRINT_DPI,
    include_tiff=False,
    include_mp4=False,
    include_gif=False,
    video_scale=1.0,
    video_frame_cap=None,
)
```

What an export bundle holds: the choices of the app's **Export bundle**.

By default a bundle holds a PNG and an SVG of every trial's figure and its settings file, and no tables.

Attributes:

- **`include_png`** (`bool`) – A PNG of each figure.
- **`include_svg`** (`bool`) – An SVG of each figure.
- **`include_pdf`** (`bool`) – A PDF of each figure.
- **`include_html`** (`bool`) – An interactive HTML page of each figure. It needs no browser to build; PNG, SVG, PDF, TIFF and the videos need Chrome, Chromium or Edge.
- **`include_plot_config`** (`bool`) – Each figure's settings file, plot_config.json, which reopens the figure in the app.
- **`include_annotations`** (`bool`) – The exported trials' annotations, and those on their fixations and words, as one annotations.json, the file 🗂️ Data → Annotations imports. The fixations and word tables then say what is annotated on each row (annotation_flagged, annotation_tags). Off by default, since notes can be personal.
- **`include_fixations`** (`bool`) – Each trial's fixations table.
- **`include_raw_gaze`** (`bool`) – Each trial's raw gaze samples, as recorded.
- **`include_measures`** (`bool`) – Each trial's words table with the reading measures the dataset brought. The bundle computes none.
- **`include_analysis_family`** (`bool`) – The app's computed measures, where they are enabled.
- **`combine_trials`** (`bool`) – Write each table once, every exported trial in it, as aggregate/all\_<table>, instead of one file per trial.
- **`separable_layers`** (`bool`) – Also write each layer of a figure (word boxes, fixations, saccades, heatmap, labels, stimulus image) as its own file under layers/, in the chosen formats other than HTML, or SVG when there are none.
- **`table_format`** (`ExportTableFormat`) – "csv", "parquet" or "both".
- **`png_scale`** (`int`) – The PNG and TIFF scale factor, 1 to 4, when no print width is set.
- **`path_pattern`** (`str`) – Where each file goes in the ZIP. {artifact} and {ext} name the file; every other placeholder is a trial's field, such as {participant_id}, or a metadata field, such as {trials.condition}.
- **`title_pattern`** (`str`) – A title drawn on each figure, with the same placeholders. Empty for none.
- **`caption_pattern`** (`str`) – A caption, likewise.
- **`dataset_name`** (`str`) – What {dataset_name} stands for, and the dataset the README names. "Sample data", the name the app's dataset list gives the sample data, also cites the corpus it comes from, unless a dataset of yours saved on this computer has that name.
- **`metadata_fields`** (`tuple[str, ...] | None`) – The participant metadata fields written to metadata/participants.\*: None for every field, a tuple for those (beside the participant id), an empty tuple to leave the table out. Reader attributes can identify a person, so each field can be left out.
- **`trial_metadata_fields`** (`tuple[str, ...] | None`) – The same for the trial metadata table.
- **`text_metadata_fields`** (`tuple[str, ...] | None`) – The same for the text metadata table.
- **`html_self_contained`** (`bool`) – HTML figures embed the plotting library, so they open offline, about 4.8 MB larger each, instead of loading it from cdn.plot.ly.
- **`scope`** (`Scope`) – The trials the bundle covers: AllTrials, OneTrial, OneParticipant, OneText or SomeTrials.
- **`screens`** (`tuple[str, ...] | None`) – Which screens of a multipart trial go in, by screen id, one id across trials (OneStop's "Paragraph"). None for every screen; a trial showing none of them is left out.
- **`compact_png`** (`bool`) – Compress PNG figures and layers losslessly: the same pixels in a smaller file, for a slower build.
- **`width_mm`** (`float | None`) – Size each PNG, TIFF, SVG and PDF figure to this print width in mm. None keeps each figure's own size.
- **`dpi`** (`int`) – The PNG and TIFF resolution at width_mm.
- **`include_tiff`** (`bool`) – A TIFF of each figure.
- **`include_mp4`** (`bool`) – An MP4 video of each trial's replay, replay.mp4, as animate_scanpath builds it. A trial with nothing to replay is listed in index.csv with the reason.
- **`include_gif`** (`bool`) – The same as an animated GIF.
- **`video_scale`** (`float`) – The videos' size against their size on screen, 0.5 to 2.
- **`video_frame_cap`** (`int | None`) – The most frames drawn for each video, for a faster build. A video lasts as long either way. None for every frame.

### AllTrials

```
AllTrials(ignore_filters=False)
```

Every trial the bundle is given.

Attributes:

- **`ignore_filters`** (`bool`) – In the app, the whole dataset rather than the trials the filters keep; the README says which.

### OneTrial

```
OneTrial(participant, trial)
```

One participant's reading of one trial.

Attributes:

- **`participant`** (`str | None`) – The participant id. None (nothing picked) matches no trial, as in every scope.
- **`trial`** (`str | None`) – The trial id.

### SomeTrials

```
SomeTrials(trials)
```

The trials listed, whoever read them.

Attributes:

- **`trials`** (`tuple[tuple[str, str], ...]`) – (participant, trial) id pairs.

#### missing_from

```
missing_from(combos)
```

The listed pairs that are no trial of `combos`.

### OneParticipant

```
OneParticipant(participant)
```

Every trial one participant read.

Attributes:

- **`participant`** (`str | None`) – The participant id.

### OneText

```
OneText(text)
```

Every reading of one text.

Attributes:

- **`text`** (`str | None`) – The text id: its unique_text_id where the trials carry one, else its text_id.

## Recovery cache

Use `add_dataset` to save a dataset on this computer. Launch `scanpath-studio` to inspect it. `app_link` returns a URL for a reading with options such as `show_heatmap=True`. Open the URL while the local app is running. Before using `remove_dataset`, export any annotations you need. Removing a dataset deletes its saved annotations and metadata too.

```
sps.add_dataset(
    "Pilot 3",
    words="pilot3/ia_report.csv",
    fixations="pilot3/fixation_report.csv",
    canvas_size=(1920, 1080),
)
url = sps.app_link("Pilot 3", "p07", "t12", show_heatmap=True)
pair = sps.app_link("Pilot 3", "p07", "t12", link_params={"compare": "p08:t12"})
```

### add_dataset

```
add_dataset(
    name,
    words=None,
    fixations=None,
    *,
    raw_gaze=None,
    word_schema=None,
    fixation_schema=None,
    raw_gaze_schema=None,
    trial_screens_manifest=None,
    keep_columns=None,
    derive=None,
    merge_character_boxes=False,
    missing_codes=None,
    drop_repeated_rows=False,
    encoding=None,
    delimiter=None,
    header=True,
    setup_file=None,
    canvas_size=None,
    setup=None,
    description=None,
    select=True,
    replace=False,
    _trial_metadata=None,
)
```

Add a dataset to the app's dataset list from a script.

The tables load as load_scanpath_data and load_raw_gaze load them, and the dataset is saved where a local app keeps the datasets added with ➕ **Add dataset** (the recovery cache, see cache_status). Start the app with `scanpath-studio` and it is in the list, opened unless `select=False`. An app already open shows it once its browser tab is reloaded. The same as `scanpath-studio add`.

A copy of the files the tables were read from is saved in the cache with the dataset, so ✏️ **Edit dataset** can read them again under another mapping, every column included. It never leaves the app. A dataset with any table given as a data frame, or with a `trial_screens_manifest`, keeps no copy: the editor then offers only the columns the dataset kept.

It works for a local app only: the app on this computer, the desktop app, or a `scanpath-studio run` on this machine. A hosted app keeps no saved datasets.

Parameters:

- **`name`** (`str`) – The name the dataset list shows. A built-in source's name is refused.
- **`words`** (`TablesLike | None`, default: `None` ) – The Words table, in any form load_scanpath_data takes.
- **`fixations`** (`TablesLike | None`, default: `None` ) – The Fixations table, in the same forms.
- **`raw_gaze`** (`TablesLike | None`, default: `None` ) – The Raw gaze table, in the same forms. Any one of the three tables is enough.
- **`word_schema`** (`dict[str, Any] | None`, default: `None` ) – The Words table's column mapping, replacing auto-detection, as load_scanpath_data takes it. The app shows it as the dataset's mapping, and ✏️ Edit dataset starts from it.
- **`fixation_schema`** (`dict[str, Any] | None`, default: `None` ) – The same for the Fixations table.
- **`raw_gaze_schema`** (`dict[str, Any] | None`, default: `None` ) – The same for the Raw gaze table, as load_raw_gaze takes it.
- **`trial_screens_manifest`** (`dict[str, Any] | None`, default: `None` ) – As load_scanpath_data takes it.
- **`keep_columns`** (`Iterable[str] | None`, default: `None` ) – As load_scanpath_data takes it.
- **`derive`** (`DeriveLike | None`, default: `None` ) – Columns to make from the file names, as load_scanpath_data takes it. The dataset keeps the rules, so ✏️ Edit dataset makes the columns again and Share → Code writes them.
- **`merge_character_boxes`** (`bool`, default: `False` ) – As load_scanpath_data takes it. ✏️ Edit dataset can turn it off again.
- **`missing_codes`** (`Iterable[float] | None`, default: `None` ) – The numbers the files write for "no value", as load_scanpath_data takes them, for all three tables.
- **`drop_repeated_rows`** (`bool`, default: `False` ) – Leave out rows that repeat an earlier one, as load_scanpath_data does. ✏️ Edit dataset can change this and missing_codes.
- **`encoding`** (`str | None`, default: `None` ) – The text files' encoding, as load_scanpath_data takes it.
- **`delimiter`** (`str | None`, default: `None` ) – What separates their columns, as load_scanpath_data takes it.
- **`header`** (`bool`, default: `True` ) – Off when the first row of the text files holds data, as load_scanpath_data takes it.
- **`setup_file`** (`SetupFileLike | None`, default: `None` ) – A setup saved with the import screen's Download setup file, as load_scanpath_data takes it, for all three tables. Its recording setup is the dataset's when neither canvas_size nor setup is given and the file states a screen.
- **`canvas_size`** (`tuple[int, int] | None`, default: `None` ) – The recording's screen, (width, height) px. Without it, the screen a table records is used, else one estimated from the extent of the data, as ➕ Add dataset suggests it. With replace, leaving out both this and setup keeps the saved dataset's setup.
- **`setup`** (`SetupSnapshot | None`, default: `None` ) – The full recording setup, an experimental_setup.SetupSnapshot (screen, monitor width, text size), in place of canvas_size.
- **`description`** (`str | None`, default: `None` ) – The sentence the 🗂️ Data page shows under its name.
- **`select`** (`bool`, default: `True` ) – Open the app on this dataset next time it starts.
- **`replace`** (`bool`, default: `False` ) – Replace the tables of the saved dataset with this name, keeping its annotations, metadata tables, share links, and its description and recording setup unless new ones are given. Without it, a name already saved is an error.

Returns:

- `str` – The name the dataset was saved under.

Raises:

- `ValueError` – No table was given, a table can't be loaded (as load_scanpath_data raises), the name is empty, too long or a built-in source's, or the saved work can't be read or was written by another version. Nothing is saved then.
- `StoredDatasetExistsError` – A dataset with this name is already saved and replace is off. A ValueError.
- `TypeError` – setup is not a SetupSnapshot.
- `RuntimeError` – Saving is turned off (SCANPATH_STUDIO_PERSIST=0).

Examples:

```
sps.add_dataset(
    "Pilot 3",
    words="pilot3/ia_report.csv",
    fixations="pilot3/fixation_report.csv",
    canvas_size=(1920, 1080),
)
```

Then run `scanpath-studio` and the app opens on *Pilot 3*. Reload a tab that is already open right away: changes made in it after the dataset was added are not saved, as when two tabs change the same saved work.

### app_link

```
app_link(
    dataset,
    participant=None,
    trial=None,
    *,
    screen=None,
    port=8501,
    animate=False,
    match=None,
    match_view=None,
    match_columns=None,
    match_selected=None,
    trial_summary_fields=None,
    link_params=None,
    illustration=False,
    eye=None,
    **figure_options,
)
```

A link that opens the local app on a dataset, a reading and a figure.

The link names the dataset as the app's dataset list shows it, the reading by its participant and trial IDs, and the figure by the options plot_scanpath takes, written as 🔗 **Share → Link** writes the same view. Open it in a browser while the app runs on this computer (`scanpath-studio` serves it at `localhost:8501`), or let `scanpath-studio open` start the app and open it. The dataset is one added in the app or with add_dataset, or one the app has itself: the sample data or a public corpus, named as its list shows it. The same as `scanpath-studio open --print`.

For a dataset saved on this computer the link also carries its share ID and a digest of its tables, as Share's does, so the app checks it is the same data. A script reads the saved tables to compute the digest. The versioned links from **Share → Code** already carry the sender's dataset reference, exact reading IDs and the defaults for omitted settings. Without a version, omitted settings keep their values in the app. The app reports a missing dataset when it opens the link.

Parameters:

- **`dataset`** (`str`) – The dataset's name in the app's dataset list, ignoring case.
- **`participant`** (`str | None`, default: `None` ) – The participant ID. Without it, a trial ID that only one participant has still opens that reading.
- **`trial`** (`str | None`, default: `None` ) – The trial ID. Without it, the app opens the participant's first trial, or the reading it last showed.
- **`screen`** (`str | None`, default: `None` ) – The screen ID of a trial recorded over several screens.
- **`port`** (`int`, default: `8501` ) – The port the app listens on.
- **`animate`** (`bool`, default: `False` ) – Open the replay instead of the static figure.
- **`match`** (`str | None`, default: `None` ) – Open the Comparisons subtab with this Match field: a column as the dataset names it (one kept with add_dataset's keep_columns, say), or "same_text" / "same_participant" for the two choices before the columns, which a dataset offers when it maps a Text ID. The link opens in Full, the only mode with that subtab. A field the dataset doesn't offer is ignored with a notice.
- **`match_view`** (`str | None`, default: `None` ) – The Comparisons subtab's View for match: "grid" (the default) or "overlay", every match on one figure.
- **`match_columns`** (`int | None`, default: `None` ) – Panels per row in the Comparisons grid for match, 1 to 4 (its Columns).
- **`match_selected`** (`bool | None`, default: `None` ) – Whether the Comparisons grid for match draws the selected trial as its first panel, before the trials that match it (its Show selected trial, off by default).
- **`trial_summary_fields`** (`Sequence[str] | None`, default: `None` ) – The fields the trial summary above the plot shows, in order, by the app's field names: canonical columns such as "participant_id" or "text_id", other columns as the dataset names them, and summary fields such as "@fixation_count". [] shows none. A field the dataset lacks is left out.
- **`link_params`** (`Mapping[str, str] | None`, default: `None` ) – Additional Share → Link parameters as unescaped strings. Share → Code fills these in, including the version of the defaults and any explicitly compared readings. For example, {"compare": "p08:t12", "cmp_screen": "Questions"} adds a second reading from this dataset. Use match for the separate Comparisons subtab. Named figure options take precedence.
- **`illustration`** (`bool`, default: `False` ) – The Illustration design, as plot_scanpath takes it; an option given beside it wins.
- **`eye`** (`str | None`, default: `None` ) – One eye, "L" or "R", of a recording with both: the app's Eye filter (None or "Both" for every eye).
- **`**figure_options`** (`Any`, default: `{}` ) – Figure options, as plot_scanpath takes them, with its fixation_index_range and illustration_label, plus palette and the replay's anim_grid_step_ms, anim_max_frames, grow_fixations, fade_fixations, grow_start, fade_opacity, trail_fixations, trail_length, gaze_spotlight, spotlight_size, spotlight_shade, estimate_onsets, fixation_gap_ms, playback_speed and autoplay. None leaves the app's own value, except where it is a choice of its own (heatmap_metric counts fixations, fixation_flags turns them off). A link carries no file, so stimulus_image and its size and origin are refused (show_stimulus_image=True draws the dataset's own pages). The app takes title and caption patterns in link_params instead of literal title and caption options.

Returns:

- `str` – The link, http://localhost:<port>/?….

Raises:

- `TypeError` – An option a link can't carry, or no figure option at all. A match that is not a string.
- `ValueError` – An empty dataset name or match, a screen without a trial, a port outside 1–65535, an unknown link parameter or a setting the app would ignore or clamp. For a versioned Share link the app checks the settings as it opens the view and warns about each invalid value.

Examples:

```
sps.add_dataset("Pilot 3", words="ia.csv", fixations="fixations.csv")
url = sps.app_link("Pilot 3", "p07", "t12", show_heatmap=True)
import webbrowser; webbrowser.open(url)
```

### remove_dataset

```
remove_dataset(name, *, missing_ok=False)
```

Remove a dataset from the app's dataset list from a script.

The counterpart of add_dataset, and the same as the dataset's **Remove** on the 🗂️ **Data** page: its tables go, with its annotations, metadata tables, description and share ID. Any dataset you added counts, in the app or from a script; the built-in and public datasets can't be removed. When the app last had it open, it next opens on its default dataset. Reload a tab that is already open right away: changes made in it after the removal are not saved. The same as `scanpath-studio remove`.

Parameters:

- **`name`** (`str`) – The name the dataset list shows, ignoring case.
- **`missing_ok`** (`bool`, default: `False` ) – Return False when no dataset has the name, instead of raising.

Returns:

- `bool` – Whether a dataset was removed.

Raises:

- `StoredDatasetNotFoundError` – No saved dataset has this name, and missing_ok is off. A LookupError.
- `ValueError` – The saved work can't be read or was written by another version. Nothing is removed then.
- `RuntimeError` – Saving is turned off (SCANPATH_STUDIO_PERSIST=0).

Examples:

```
sps.remove_dataset("Pilot 3")
```

Use `write_annotations` to tag readings for review in the app. To retrieve the reviewer’s stars, tags and notes, call `read_annotations(dataset)`. For flags and tags on individual fixations or words, pass `"fixations"` or `"words"` as the second argument.

Both functions work with imported, built-in and public datasets such as `"Sample data"`. Replace `"Pilot 3"` and the IDs below with a dataset on your computer and a reading it contains.

```
import pandas as pd

flags = pd.DataFrame({"participant_id": ["p01"], "trial_id": ["3"], "tags": "Review"})
sps.write_annotations("Pilot 3", flags)
sps.read_annotations("Pilot 3")
sps.read_annotations("Pilot 3", "fixations")  # or "words"
```

### read_annotations

```
read_annotations(dataset, table='trials')
```

Read what was annotated on a dataset: its trials, fixations or words.

What the 🗂️ **Data** page's **Annotations** shows for a dataset, read from the app's saved work on this computer: what reviewers marked in the app, for an analysis to use. The dataset is one you added (in the app or with add_dataset), or a built-in or public one such as `"Sample data"` or `"PoTeC"`. An app that is open saves an edit within moments of it being made.

Parameters:

- **`dataset`** (`str`) – The name the dataset list shows, ignoring case. The sample data is also found by its token, "Bundled demo".
- **`table`** (`str`, default: `'trials'` ) – "trials" (the default) for the stars, tags and notes on readings, "fixations" or "words" for the flags and tags on single fixations or words.

Returns:

- `DataFrame` – One row per annotated reading, fixation or word. Every table has participant_id, trial_id and, on a dataset recorded over several screens, screen_id (blank on an annotation of the whole trial). Trials add star (bool), tags (a list of text) and note (text, "" when none). Fixations add fixation_id, eye, flagged (bool) and tags, then the fixation's order_in_trial, timestamp_ms, duration_ms, x, y, and the word_id and text of its word. Words add word_id, flagged and tags, then the text_id and the word's text. What describes the fixation or word comes from the dataset, and is blank where it doesn't record it, and on a public corpus, which is not loaded. Ids are text, spelled as the app lists them. The columns carry these names whatever the dataset calls its own, as the app's annotations.json does. Empty, with the same columns, when nothing is annotated.

Raises:

- `StoredDatasetNotFoundError` – No saved, built-in or public dataset has this name. A LookupError.
- `ValueError` – table is none of the three, or the saved work can't be read or was written by another version.

Examples:

```
marked = sps.read_annotations("Pilot 3")
excluded = marked[marked["tags"].map(lambda tags: "To exclude" in tags)]

fixations = sps.read_annotations("Pilot 3", table="fixations")
to_check = fixations[fixations["flagged"]]
```

### write_annotations

```
write_annotations(dataset, annotations, *, mode='merge')
```

Save annotations on a dataset's trials, fixations or words from a script.

A quality-control script can tag the readings it flags, and reviewers find them in the app — under the trial's **Annotations**, and with the ⭐ / tag trial filters. The dataset is one you added (in the app or with add_dataset), or a built-in or public one such as `"Sample data"`; the annotations are saved with it on this computer, as the 🗂️ **Data** page's **Annotations → Import** saves an imported file.

In `"merge"` mode the tags you give are added to the ones a reading, fixation or word has, and a star, note or flag replaces its own; what a row leaves blank, an empty note included, stays as it was. This differs from the app's **Import**, which adds new annotations and keeps or swaps one that differs. `"replace"` makes the dataset's annotations exactly the ones given (a table replaces only its own kind: trials, fixations or words), and is refused when none of the ones given is in the dataset, so a file made for another dataset deletes nothing.

Each reading is looked up in the dataset's tables, as the trial picker lists it. One the dataset does not have is left out and listed in the result's `unknown`; a fixation or word it does not have is listed in `unknown_items`. One given without its `screen_id` or `eye` is annotated on each screen and eye with that ID. A public corpus, and a hand-drawn sample you may have edited, are not loaded to check: every reading given is saved, and one the dataset lacks is never shown. A browser tab that has the app open shows the new annotations once reloaded. Edits made in it in the meantime are kept beside them, except an edit of the same reading, which the tab reports as a conflict.

Parameters:

- **`dataset`** (`str`) – The name the dataset list shows, ignoring case. The sample data is also found by its token, "Bundled demo".
- **`annotations`** (`DataFrame | list[dict[str, Any]] | dict[str, Any] | str | Path`) – A table with participant_id, trial_id (or unique_trial_id, which wins when there are both, as the trial picker lists it), optionally screen_id, and any of star (true/false), tags (a list, or text with tags separated by ;) and note. With a fixation_id column (and an optional eye), or else a word_id one, each row annotates that fixation or word instead, with flagged (true/false) and tags. These are the tables read_annotations returns. Rows on the same reading or item add their tags together. Or the app's exported annotations.json: its records, the parsed file, or the path to it, where two records on one reading must agree. favorite, an older name of star, is read too. A path ending in .csv is read as a table.
- **`mode`** (`str`, default: `'merge'` ) – "merge" (the default) or "replace".

Returns:

- `AnnotationsWriteResult` – An AnnotationsWriteResult: how many readings were written, how many are annotated now, and the ones the dataset does not have.

Raises:

- `StoredDatasetNotFoundError` – No saved, built-in or public dataset has this name. A LookupError.
- `ValueError` – mode is neither "merge" nor "replace"; the annotations are not in a form above (a missing id column, a star that is not true or false, two rows on one reading with different notes); "replace" names no reading the dataset has; or the saved work can't be read or was written by another version. Nothing is saved then.
- `TypeError` – annotations is none of the forms above.
- `RuntimeError` – Saving is turned off (SCANPATH_STUDIO_PERSIST=0).
- `OSError` – The dataset is the bundled demo, whose readings are read from its sample data, and that is not downloaded yet and the download failed (see load_sample_data). Nothing is saved then.

Examples:

```
words, fixations = sps.load_scanpath_data(
    "pilot3/ia_report.csv", "pilot3/fixation_report.csv", names="canonical"
)
counts = fixations.groupby(["participant_id", "trial_id"]).size()
flagged = counts[counts < 20].reset_index()[["participant_id", "trial_id"]]
flagged["tags"] = "Few fixations"
result = sps.write_annotations("Pilot 3", flagged)
print(result.written, "readings tagged;", len(result.unknown), "not found")
```

### add_annotations

```
add_annotations(words, fixations, annotations)
```

Put the flags and tags of an annotations file on the tables, for a figure to mark or hide the annotated fixations and words.

Each table gains `annotation_flagged` (true or false) and `annotation_tags` (text, separated by `;`), the columns an export_bundle table has. A figure reads them for the `"flagged"` and `"tagged"` rules of `fixation_flags` and for `highlight_column="annotation_flagged"` or `"annotation_tags"`.

Parameters:

- **`words`** (`DataFrame`) – The words table, of one trial or many.
- **`fixations`** (`DataFrame`) – The fixations table.
- **`annotations`** (`DataFrame | list[dict[str, Any]] | dict[str, Any] | str | Path`) – The app's exported annotations (🗂️ Data → Annotations → Export), in any form write_annotations takes.

Returns:

- `tuple[DataFrame, DataFrame]` – The words and the fixations, each a copy with the two columns.

Raises:

- `ValueError` – The annotations are not in a form write_annotations takes.
- `TypeError` – annotations is none of those forms.

Examples:

```
words, fixations = sps.add_annotations(
    words, fixations, "pilot_3_annotations.json"
)
fig = sps.plot_scanpath(
    words,
    fixations,
    fixation_flags={"tagged": {"mode": "Highlight", "tags": ["Regression"]}},
    highlight_column="annotation_flagged",
)
```

### AnnotationsWriteResult

```
AnnotationsWriteResult(
    dataset, written, annotated, unknown, unknown_items
)
```

What write_annotations did.

Attributes:

- **`dataset`** (`str`) – The dataset's name, as the dataset list shows it.
- **`written`** (`int`) – How many readings the annotations were written on.
- **`annotated`** (`int`) – How many readings of the dataset are annotated now.
- **`unknown`** (`DataFrame`) – The readings the dataset does not have, which were left out: participant_id, trial_id and screen_id (blank on a whole trial). Empty when every reading was found.
- **`unknown_items`** (`DataFrame`) – The fixations and words the dataset does not have on a reading it does, which were left out: participant_id, trial_id, screen_id, and fixation_id and eye, or word_id. Empty when every one was found.

### cache_status

```
cache_status()
```

Describe the recovery cache a local run keeps, without launching the app.

A local or desktop app stores completed uploaded datasets (with a compressed copy of the files a dataset was added from, where it keeps one), column mappings, view settings, saved designs, metadata tables and annotations under your cache folder, so a refresh or a restart resumes where it left off. A hosted deployment, such as the online demo, keeps none. The same information is on the app's **Data Management** page under *Dataset library*, and in `scanpath-studio cache`.

| Key                                              | What it holds                                                                                                                                |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `enabled`, `directory`                           | Whether caching is on, and where                                                                                                             |
| `exists`, `readable`                             | Whether its manifest is there and can be read                                                                                                |
| `datasets`                                       | Each stored dataset's name, per-frame row counts and size in bytes                                                                           |
| `rows`, `bytes`, `saved_at`                      | The totals, and when it was last written                                                                                                     |
| `annotations`, `designs`, `metadata`, `settings` | What else is stored                                                                                                                          |
| `damaged`                                        | Each stored dataset whose entry or files are broken, with the reason. The app restores the others and keeps that one rather than dropping it |
| `damaged_metadata`                               | Why the stored metadata tables would not restore; `""` when they would                                                                       |

Returns:

- `dict[str, Any]` – The status, as a dict with the keys above. Delete the cache with clear_cache.

### clear_cache

```
clear_cache()
```

Delete the recovery cache.

Removes only the files the app wrote (`manifest.json` and the datasets' Parquet files); anything else in the folder is left alone. A *running* local app writes its session back out at its next change, so start it with `scanpath-studio run --no-persist` or `SCANPATH_STUDIO_PERSIST=0` to stop that.

Returns:

- `dict[str, Any]` – The cache's status afterwards, as cache_status gives it.

## Version and updates

### version_info

```
version_info()
```

Return version and installation details without a network request.

The same is in the app's Help → About & citation, and in `scanpath-studio version`.

| Field                 | What it holds                                                                                                                                                                                                                                       |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `version`             | `scanpath_studio.__version__`: the release itself (`"0.35.0"`), or between releases a PEP 440 version that sorts after it. `"0.35.0.post3+g8f18219"` is three commits after v0.35.0, at commit `8f18219`; it ends `.dirty` with uncommitted changes |
| `release`             | The release it descends from (`scanpath_studio.__release__`)                                                                                                                                                                                        |
| `channel`, `docs_url` | `"stable"` or `"dev"` and the matching documentation URL                                                                                                                                                                                            |
| `distance`            | The commits since, `None` when unknown                                                                                                                                                                                                              |
| `commit`, `dirty`     | The commit, and whether there were uncommitted changes                                                                                                                                                                                              |
| `source`              | How it was worked out: `"checkout"` (`git describe`), `"stamp"` (a desktop bundle's build stamp), `"vcs"` (a `pip install git+…`) or `"release"`                                                                                                    |

Returns:

- `BuildInfo` – The build, as a BuildInfo. Its describe() says it in a sentence.

### check_for_updates

```
check_for_updates(timeout=5.0)
```

Check GitHub for a newer release.

The one call here that uses the network, and only when made. It reads the latest release from `api.github.com` (drafts and pre-releases excluded), compares it with version_info, and never raises. The same check is available under Help → About & citation → App details → *Check for updates* in a local install or the desktop app, and from `scanpath-studio version --check`.

| Field        | What it holds                                                                                                                                                             |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `status`     | `"up_to_date"`, `"update_available"`, `"ahead"` (a development build past the latest release) or `"error"` (offline, no answer within `timeout` seconds, rate-limited, …) |
| `message`    | The status, in a sentence                                                                                                                                                 |
| `command`    | With an update available, the shell command that updates this install: `pip install -U scanpath-studio`, `uv tool upgrade scanpath-studio`, `git pull`, …                 |
| `latest.url` | The release notes                                                                                                                                                         |
| `download`   | In the desktop app, the archive for this computer                                                                                                                         |

Parameters:

- **`timeout`** (`float`, default: `5.0` ) – How long to wait for GitHub, in seconds.

Returns:

- `UpdateCheck` – The answer, as an UpdateCheck.

## Citation

### cite

```
cite(format='bibtex', corpus=None)
```

Return a citation for Scanpath Studio and, optionally, a public corpus.

The same entries as the app's Help → About & citation and *Cite* buttons, and `scanpath-studio cite`. Every figure, replay and page `save_figure` writes also carries the citation in its file metadata.

```
print(sps.cite())                       # BibTeX
print(sps.cite("apa", corpus="onestop"))  # APA, plus OneStop's reference
```

Parameters:

- **`format`** (`str`, default: `'bibtex'` ) – "bibtex", "apa", "ris" (Zotero, Mendeley, EndNote), "csl-json", or "credit" — one sentence to paste into a figure caption.
- **`corpus`** (`str | None`, default: `None` ) – A public corpus, such as "onestop", to add its citation after the software's; None for the software alone. An unknown name's error lists them all.

Returns:

- `str` – The citation as text (APA without Markdown).

Raises:

- `ValueError` – For an unknown format or corpus.

## See also

- [Export and share](https://lacclab.github.io/scanpath-studio/dev/guides/exporting/index.md): the [batch pattern](https://lacclab.github.io/scanpath-studio/dev/guides/exporting/#batch-pattern) for many trials, and [GIF/MP4 replays](https://lacclab.github.io/scanpath-studio/dev/guides/exporting/#replays-as-gif-or-mp4).
- [CLI reference](https://lacclab.github.io/scanpath-studio/dev/cli/index.md): the same figures from the command line.
