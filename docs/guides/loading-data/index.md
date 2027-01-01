---
title: "Load eye-tracking data"
description: "Load your own eye-tracking data from EyeLink, Tobii, Gazepoint, SMI, Pupil Labs, OGAMA or popEye, with fixations, word boxes and raw gaze, or open a public reading corpus."
---

# Data Management

Load your own data, open a public dataset, or try the sample data.

<figure class="sps-screenshot" markdown>
![A dataset in Data Management, with participant and trial counts, averages and the number of trials containing each type of data](../../assets/screenshots/data-page.webp)
</figure>

## Choose a dataset

Pick a dataset in **Select dataset** above the plot or open **Dataset library**
on the :material/database: **Data Management** page.

An installed copy (the desktop app or `scanpath-studio`) starts with no dataset
open. The Scanpath View shows its usual page with **Select dataset** reading
*No dataset open*, and **Open your recordings** where the scanpath would be:
**Import files** opens the steps under
[Add your own data](#add-your-own-data), **Draw a scanpath** opens the drawing
canvas, and the line under them opens **Sample data** or **Dataset library**. Once you have datasets of your own, **Your datasets** names
them there, one click each, and **Dataset library** lists every dataset, not
only the public ones. Once you open a dataset, the app reopens it the next time
it starts. A link opens the dataset it names, and the online app opens the
sample data.

- **Sample data** includes 36 readings by four L1 English readers, two for each of 18 paragraphs, from [OneStop](public-datasets.md). Two readers read the same 12 paragraphs; the other two read the same 6, one of them after a preview of the question and one without it. Each reading keeps every screen the reader saw: the article's title (first paragraph only), the question preview (for those who had one), the paragraph, the question, the answers and the feedback. The **QA** screen shows the question and the answers as the reader met them: the question appeared first and the answers joined it on the same display. Its fixations are on the Questions and Answers screens too, so Corpus Analysis and the dataset counts leave the QA screen out. Each screen has the experiment's own stimulus image, placed where the experiment drew it. In the app, the Answers and QA screens open on that image, because it shows the letters a) to d) beside the answers, which the word boxes leave out; switch it under **Stimulus**. The 1,000 Hz EyeLink samples cover each screen from its onset to the response that ended it. Each sample keeps its timestamp, screen coordinates, pupil area in tracker units and tracked eye. During tracking loss the coordinates and the pupil area are blank. An installed copy downloads it (about 13 MB) from **Dataset library** the first time it is opened; **Select dataset** lists it once it is on your computer.
- To draw on a **Sample data** reading, select it in Scanpath View and choose
  **+ → Draw this reading**. The same action appears beside the dataset name in
  **Data Management**. The drawing editor opens a copy of the trial's paragraph
  with the reader's fixations. You can change the text, move a fixation or add a
  visit. **Save dataset** creates a dataset of your own, labelled *synthetic
  data* in its figures, and leaves the sample data as it was. In the drawing
  editor, **Start from a Sample data reading** lets you load another reading.
  **Undo** brings back the draft it replaced. The text and fixations come from
  [OneStop](public-datasets.md), so cite it when you publish such a drawing. In
  Python,
  [`sample_reading_draft`][scanpath_studio.api.sample_reading_draft] gives
  the same draft as JSON, which the CLI's `--authoring` renders.
- **+** → :material/upload: **Import files**: your own tables.
- **+** → :material/draw: **Draw a scanpath**: write a text and place its
  fixations by hand.
- **+** → :material/public: **Open a public dataset**: a published
  eye-tracking corpus, listed in **Dataset library**. See
  [Public datasets](public-datasets.md) for what each one holds.

### Draw a scanpath

Choose **+ → Draw a scanpath** and click **Try a sentence**. Click the first
word, the third word, then the first again. Each click adds a fixation,
a pause in the reader's gaze. **Play preview** shows the three visits in order.
For your own drawing, paste a passage into **Stimulus text** and press Tab. You
can also draw without text. Editing the passage keeps any fixations you've
already placed.

- In **Draw** mode, click a word or an empty spot to add a fixation. With the
  keyboard, tab to the first word, use the left and right arrow keys to move
  between words and press Enter to add a fixation.
- To set the duration as you draw, hold on a word or an empty spot until
  **220 ms** appears. Drag right or up to lengthen the fixation, left or down
  to shorten it. Release to place the marker where you first pressed.
- To change the duration of a fixation you've placed, select its marker and drag
  the small handle beside it, right for longer or left for shorter.
- Drag a marker to move its fixation, in either mode. On a touch screen, choose
  **Select & move** first. Press Escape to cancel a drag or **Undo** to reverse
  it after release.
- To move a word, choose **Select & move** and drag it. To resize its box, click
  it and drag a corner. The fixations stay where they are. **Reset word boxes**,
  under the **Words** table, gives every word its first place and size back. A
  longer passage moves the words after it, but not the ones you placed yourself.
- **Add one fixation per word** places a 220 ms fixation at the center of
  every word. When you already have a path, **Reset to one fixation per word**
  replaces it. **Clear fixations** removes the path and keeps the passage.
  **Undo** restores the previous drawing after either action.

The tables beside the canvas hold the same drawing as numbers. Click a value to
change it. The button at the left of the toolbar hides them.

- **Fixations** lists each fixation's place in the reading order, word, position
  and duration. A new number in **#** moves the fixation there. Selecting a
  marker selects its row, and the other way round.
- **Words** lists the edges of each word's box, its number of fixations and its
  total fixation duration. A new edge resizes the box. Select a row to highlight the word and its fixations on the canvas.

A fixation counts towards the word it lies on, so its **Word** changes when you
move it. If it belongs to another word, for example because it landed just next
to it, select the fixation, right-click that word and choose
**Assign fixation … to this word**.
The choice holds until you move the fixation again.

Right-click a fixation to edit its duration, copy its values, replay from
that visit or delete it. Right-click a word to add a visit or assign the
selected fixation to it without moving the marker. Right-click empty space to
add a fixation or move the selected one there. You can also touch and hold,
then release without dragging, or press ++shift+f10++ on a focused word or
marker. Press Escape to close the menu without changing the selection.

**Layers** shows or hides the lines between fixations (saccades), fixation
numbers and word boxes. These choices affect only the editor.

#### Draw several trials

The trial's participant ID, name, text ID and condition are beside its text.
**Add trial** lets you reuse the passage with an empty path, copy the passage
and fixations, or start with a new passage. For example, to draw another
reader's path over the same text, choose **Same passage, empty path** and enter
the second participant's ID.

Switch trials above the text. Each has its own undo history. If you edit a
shared passage, only the current trial's text changes, and it gets a text ID of
its own. **Review** lists the trials and their fixation counts. To save the
dataset, give every trial at least one fixation.

**Close** keeps a new draft in the current session. Choose **+ → Resume
drawing** to continue. **Save dataset** opens the current trial in Scanpath
View. To revise the dataset, click **Edit drawing** beside its name in
Scanpath View or Data Management. **Save changes** updates the dataset.
If you remove a saved trial or change its participant ID, use **Save as copy**
to keep the original readings and their annotations together.

To continue on another computer, choose
**Download draft (JSON)** in the editor or download the draft from **Share**.
Open the file under **Load a saved draft**. The file keeps all trials,
including unfinished ones. Studio still opens older drawings. Drafts with
multiple trials, custom trial details or words you moved or resized need a version that
supports them.

## What your data needs

Start with a Fixations, Words or Raw gaze table. To see a scanpath over
the text, load Fixations and Words together. Match the participant and trial
IDs across the tables and use the same screen coordinates for both.
You can add other tables later.

For a separate example of importing mixed-script tables, use the bundled
`sample_data/mixed_script_words.csv` and `sample_data/mixed_script_fixations.csv`.
The two synthetic lines combine Hebrew, Arabic, English, digits and punctuation.
Use an 800 × 250 px canvas to see the recorded layout. The tenth fixation revisits
the Arabic word on the second line.

| Table | Contents |
| --- | --- |
| Fixations | One row per fixation: trial ID, x/y or a word ID, and optionally a duration |
| Words (interest areas) | One row per word: trial ID, word ID and word box |
| Raw gaze | One row per gaze sample: trial ID, x and y |
| Participants | One row per participant, with metadata |
| Trials | One row per trial, with metadata |
| Texts | One row per text, with metadata |

The app uses column names to suggest a mapping. If your file calls the
reader `subject`, check that **Participant ID** points to `subject`.
[Column names](column-names.md) lists recognized names and required fields.
Under **Extra fields to keep**, select other columns you need, such as
condition. You can use metadata fields to filter, sort and group trials.

In a **Trials** metadata table, a row applies to everyone with the same
trial ID by default. If a row describes one reader’s trial, choose the
reader column under **Participant ID for this trial (optional)**. The app
then matches both IDs.

### Files and units { #tables }

- CSV, TSV, TXT, DAT, Parquet, Feather, Excel, R data (`.rda`, `.RData`,
  `.rds`), or a ZIP of these files. When a text file's columns, letters or
  column names come out wrong, see [Text files](#text-files). For a file saved
  from R, see [R data files](#r-files).
- **Positions** use pixels. If the tracker recorded fractions of the screen
  (for example, Gazepoint’s `FPOGX` and `FPOGY` or Pupil Labs’ normalized
  positions), enter the recording resolution under **Recording setup** so
  the fixations line up with word boxes in pixels. The import shows which
  resolution it used. The default is 2560 × 1440 px. For Pupil Core, the
  app also reverses `norm_pos_y` because it counts up from the bottom.
  In Python, pass `screen_size=(1920, 1080)` to `load_scanpath_data` or
  `load_raw_gaze`, or set `screen_size` in the column mapping. On the command
  line, use `--screen-size 1920x1080`. The `render` command also accepts
  `--canvas`.
- **Times** use milliseconds. The app converts columns labeled `[s]`,
  `[μs]` or `[ns]` and shows the conversion under the field. If the header
  gives no unit, open **More fields** for that table and choose the unit
  used in the file, such as **Seconds**. The dataset keeps this choice.
  The import warns when fixation start times and durations appear to use
  different units. For example, older Tobii Pro Lab exports record
  `Recording timestamp` in microseconds.
- Choose the **Trial ID** columns that distinguish trials within a participant.
  For example, when trial numbers restart each session, map session and trial
  number together, in the same order in every table. Studio uses that choice
  as given. A label such as `T_r2` is an ordinary ID.
- A blank duration stays blank, including in exports. A recorded zero stays
  zero. If a reading has only some start times, the rows keep their input
  order. A replay asks before it estimates the missing ones, only to play
  them. Tables and exports leave them blank.
- If the file has no fixation durations, leave **Duration (ms)** empty.
  Markers then have one size and the heatmap counts fixations. Playback
  uses recorded start times when available. If any are missing, choose
  **Replay with estimated times** to proceed. When both durations and
  start times are absent, playback uses 250 ms per fixation. The estimates
  stay out of your data. For word-level measures,
  [map the columns in your Words table](#reading-measures).
- If your export mixes fixations with other events, map **Event type**
  to the column that identifies each event, such as Tobii Pro Lab’s
  `Eye movement type` or SMI BeGaze’s `Category`. Look under **More fields**
  if needed. The app keeps rows marked `Fixation` or `0`. If each sample
  repeats a fixation, also map **Fixation ID**. Within a reading and screen,
  rows with the same fixation ID, duration and position then count as one
  fixation. The import reports how many rows it left out.
- If a recording identifies each eye (for example, in `Eye L/R` or
  `EYE_USED`), the app reads left and right as `L` and `R`. For binocular
  readings, choose **Eye** in the trial filters. **Both** combines the
  eyes in time order. **Left** or **Right** keeps that eye’s fixations and
  samples across views and renumbers fixations within each reading.
  Use `eye=` in a link, `--eye` with `render`, `export` or `open`, or `eye=`
  with `load_scanpath_data` and `load_raw_gaze` in Python. For tables already
  loaded in Python, use `choose_eye`.
- A word box can supply either missing coordinate for display. An existing
  coordinate stays where it was recorded. Both missing coordinates put the
  fixation at the center of the word. Exports keep the recorded coordinates.
  To place each one where it landed in the word, map **Landing letter** (1 is
  the word's first letter) or **Landing offset (px)** (from the word box's
  left edge), under the table's **More fields**. A blank or out-of-word value uses the center, and the import
  says how many did.
- Word boxes as `x/y/width/height` or EyeLink's `IA_LEFT/RIGHT/TOP/BOTTOM`
- Raw gaze from a sample report with a column per eye and one for the
  binocular average, such as EyeLink's `AVERAGE_GAZE_X`, `LEFT_GAZE_X` and
  `RIGHT_GAZE_X`: the average is mapped when it holds values, otherwise the
  eye that was recorded. A `.` in a number column reads as a missing sample.
- Leave **Word order** on **Automatic** to use numeric Word IDs as positions.
  In a mixed column such as `w1` and `2`, automatic mode reads the number and
  leaves the text ID blank. For a column of text IDs only, the order of rows
  in the Words table sets their positions.
- If Word IDs mix numbers and text, choose **Row order** to keep each
  ID as a label. This sets word positions from top to bottom in the Words
  table. For example, if the rows list 10, 30 and 20, a movement from 30
  to 20 counts as forward. You can also choose a column with distinct
  whole-number positions on each screen. Both options match the **Word ID**
  in the Fixations table to the original label in the Words table.
- Several files for one table, such as one file per trial, are stacked into
  one table, with each file's name in a `source_file` column. When an ID is
  only in the file name, use **Extract IDs from file names or columns** to extract it into a
  column you can map. When you click **Apply**, a derived column named like an
  ID, such as `participant`, `trial` or `stimulus`, fills that ID field if it
  is empty. With no Participant ID mapped, Fixations or Raw gaze files that
  hold the same trial are read as one participant, and the import says so.
  Some exports (Gazepoint's) name the participant only in the file name: map
  Participant ID to `source_file`, or derive it from part of the name. In
  code, the loaders' `derive=` and the CLI's `--derive` do the same
  ([below](#ids-in-file-names)).
- Trial and Text IDs are matched exactly, so spell them the same way in both
  tables, including upper and lower case. The import screen says when they
  differ only in case.
- The typeface the text was shown in, as Words columns, makes the word labels
  match a stimulus image: `stimulus_font_px` (the font size in screen pixels),
  `stimulus_font_family` (a CSS font family) and `stimulus_font_weight` (a CSS
  weight such as `700`, or `bold` / `normal`). The weight is read per word, so
  one bold screen, such as OneStop's article title, is labelled in bold.
- Each word is drawn in the middle of its interest area. If the experiment
  placed its text elsewhere, add one or both of these Words columns.
  `stimulus_baseline_px` is the height of the line that the word's letters stand
  on, in screen pixels from the top of the screen. `stimulus_center_px` is the
  middle of the word's letters, in screen pixels from the left; in a table with
  one row per character, give every row the middle of its whole word. A word with
  no value, or with a value outside its interest area, stays in the middle.
- Words tables with one box per character, as in Chinese or Japanese: turn on
  **Merge character boxes into word boxes**. The import screen suggests it
  when a word's rows are at different positions. On a dataset that kept a
  copy of its files, :material/edit: **Edit dataset** can turn it on or off.
  In code, pass `merge_character_boxes=True` (`--merge-character-boxes`).

### Text files { #text-files }

Commas, tabs, semicolons, vertical bars and spaces between columns are
recognized. When the first rows look wrong, open **File format** under the
upload and watch the preview change as you set:

- **Columns are separated by**: the character between two columns. **Spaces**
  is any number of spaces, as R's `write.table` writes.
- **Text encoding**: a file that isn't UTF-8 is read as Western European, and
  the import says so. Choose the encoding when letters look wrong, such as
  Hebrew (Windows-1255) for Hebrew words that read `ñôø`.
- **First row has the column names**: turn it off for a file that starts with
  data. The columns are then named `column_1`, `column_2` and so on for you to
  map. The import suggests this when the column names are numbers.

In code, pass `delimiter=`, `encoding=` or `header=False` to
`load_scanpath_data`, `load_raw_gaze` or `add_dataset`; on the command line,
`--delimiter`, `--encoding` or `--no-header`. When only one table needs a
setting, put it in that table's mapping: `{"encoding": "cp1255"}`,
`{"delimiter": "space"}` or `{"first_row_names": false}`.

### R data files { #r-files }

Upload an `.rda`, `.RData` or `.rds` file as it is, or give its path in code or
on the command line. Factors are read as their labels. R's own row names are not
read, and columns that hold lists or matrices are left out, which the import
says.

A file can hold more than one table, such as a saved workspace. The Fixations
row then reads the table that looks like fixations and the Words row the one
with word boxes, so add the same file to both rows. Raw gaze and metadata read
the table that is neither. The import says which table it read and which it left
out. When two could be meant, such as `fixations` and `fixations_clean`, it asks
you to save the one you need by itself:

```r
saveRDS(fixations, "fixations.rds")
```

A list of tables with the same columns, such as one per participant, is read as
one table, with each table's name in the `source_file` column. When you add
several such files, the file's name comes first: `monday/en_1`. In a ZIP
that also holds CSV files, an R file is read only when none of those is the
table being read.

The columns of [popEye](https://github.com/sascha2schroeder/popEye)'s fixation
report map themselves: `uniform_id` or `subid`, `trialid`, `itemid` (the text),
`fixid`, `start`, `dur`, `xs`, `ys` and `ianum` (the word). `xs` and `ys` are the
positions as recorded. To see popEye's drift-corrected positions instead, map X
and Y to `xn` and `yn`.

### Missing values and repeated rows { #cleaning }

Blank cells, `.` and `NA` in a number column are read as missing. Many tables
also write a number for "no value", such as `-99`. When a number column repeats
one, the import names it and offers **Read -99 as missing**. To list codes
yourself, use **Missing-value codes** under the table's **More fields**. Codes
apply to number columns only. Word text and participant, trial, text and screen
IDs are left alone.

When rows are exact copies of earlier ones, each copy adds to reading times and
counts. The import says how many there are, and **Remove repeated rows** leaves
them out. Two rows are copies when they agree in every column the dataset
reads. Two real fixations can agree in place and duration, so a Fixations table
needs a **Timestamp** or a **Fixation ID** for its copies to be removed. Without
either, the import only says how many rows are alike.

:material/edit: **Edit dataset** can change both for a dataset that kept a copy
of its files. In code, pass `missing_codes=[-99]` and `drop_repeated_rows=True`;
on the command line, `--missing-code -99` and `--drop-repeated-rows`. For one
table only, put `"missing_codes": [-99]` or `"drop_repeated_rows": true` in its
mapping. Setup files hold all of these settings.

### Trials over several screens { #multipart-logical-trials }

Keep the same **Trial ID** for all screens of a trial. Map **Screen ID** in
each table to distinguish, for example, the passage from its question.
Use `screen_index` to specify the order, starting at 1. Otherwise the app
uses the order in which screens appear, starting with the Fixations table
when available. Choose **Screen** in the Scanpath View to inspect one at a time.

A screen can be in one table only, such as a question screen nobody made word
boxes for. It loads with what it has, and the import names it. When no screen
is in both tables, check that **Screen ID** is mapped to the same screens.

### Reading measures { #reading-measures }

In your Words table, map the reading measures that Corpus Analysis should
use for each word in each reading. For example, an EyeLink interest area
(IA) report can supply first fixation duration (FFD), first-pass reading
time (FPRT), regression-path duration (RPD) and total fixation duration (TFD).
The app recognizes standard `IA_*` columns and
[other common names](column-names.md#reading-measures). Check the mapping
and the definitions used in your report before comparing studies.

**Skip rate** counts the words your skip column flags. In EyeLink's `IA_SKIP`,
that is every word not fixated on the first pass, including one the reader came
back to later. **Total skip rate** counts only the words never fixated. The app
takes it from the fixation count, or from the total fixation duration where a
count is missing. When you map either one, it replaces a column of your own
named `total_skip_flag`.

## Add your own data

For a walkthrough inside the import wizard, choose **Setup help → Show setup guide**.

1. Choose **+** → :material/upload: **Import files** and name the dataset.
2. Under **Data tables & column mapping**, upload your tables. Check the
   participant and trial IDs in each. For Corpus Analysis, map the
   [reading measures](#reading-measures) in the Words table and the **Text ID**
   shared by readers of the same passage.
3. Under **Recording setup**, enter the **Screen**, **Monitor width**,
   **Text size**, **Font** and **Colors** (text and background) if you know
   them. The dataset's figures then open looking like the stimulus.
4. Optionally, in the desktop app or a local install, attach the stimulus
   images: type their path in **Image files**, with the part that changes as
   a field name in braces, such as `/path/to/images/{text_id}.png`.
5. Click :material/check: **Add dataset**, then :material/route: **Open in
   Scanpath View** to see its first trial. You can also open the figure from
   **Data Management → Current dataset**.

The app redraws the text from your Words table, with one font and one text
color for all words. For stimuli that mix fonts or colors, or that show
pictures or text without an interest area (such as the labels of answer
options), use the stimulus images instead. Without a local install, upload an
image for one screen under **Stimulus → Stimulus image** in the Scanpath View.

When some fixations have no usable position, the import reports how many it can
plot. This count includes positions recovered from matching word boxes. Review
the X and Y mappings or use **Open tables** after import to inspect the rows.
You can still use a chart such as duration by fixation index without positions.

To reuse a mapping, choose **Start from** → **A dataset you added**, select
the dataset and click **Copy column mapping**. You can do this before or after
uploading your tables. Your recording setup and other import choices stay the
same. Check any columns the app couldn't match and adjust the fields before
clicking **Add dataset**. **Undo** restores the previous mapping.

Use **Copy its setup** to copy the recording setup, extra fields, column
derivation and character-box merge setting as well. To reuse a setup on
another computer, click :material/download: **Download setup file** before
**Add dataset**. On the other computer, choose **Start from** → **A setup
file** and upload the setup file and your tables. A script or the command
line reads the same file: it loads your tables with its mapping, column
derivation, extra fields and character-box merge.

??? example "Python and CLI"

    === "Python"

        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_scanpath_data(
            "ia_report.csv", "fixation_report.csv", setup_file="setup.json"
        )
        sps.add_dataset(
            "Pilot 3", "ia_report.csv", "fixation_report.csv", setup_file="setup.json"
        )
        ```

    === "CLI"

        ```bash
        scanpath-studio render --words ia_report.csv \
          --fixations fixation_report.csv --setup-file setup.json -o pilot.html
        ```

    The app detects fields the saved mapping leaves out. If you pass an
    explicit mapping such as `word_schema=` or `--word-schema`, it replaces
    both the saved mapping and automatic detection for that table. Include
    all required fields. The file’s column derivations run before your
    `derive=` rules. Extra fields are kept from each table that has them.

    The file’s screen resolution sets the scale for fractional positions
    unless you pass `screen_size=` or `--screen-size`. It also sets the
    drawing size for `add_dataset`, `render` and `export` unless you pass
    `canvas_size=` or `--canvas`.

<video class="sps-shot" controls muted loop playsinline preload="none"
       poster="../../assets/workflows/add-your-data_poster.webp" data-autoplay
       aria-label="Importing a Fixations table and a Words table">
  <source src="../../assets/workflows/add-your-data.mp4" type="video/mp4">
</video>

## Load and inspect in code

Load the same files in a script. The loaders detect column names the same way
the app does.

??? example "Python and CLI"

    === "Python"

        ```python
        import scanpath_studio as sps

        words, fixations = sps.load_scanpath_data("ia.csv", "fixations.csv")
        print(sps.list_trials(words, fixations))
        ```

    === "CLI"

        ```bash
        scanpath-studio render --words ia.csv --fixations fixations.csv --list-trials
        ```

    For raw gaze, metadata and explicit column mappings, see the
    [loaders](../../api.md#load-your-data) and [CLI input options](../../cli.md#flags-input).

### IDs in the file names { #ids-in-file-names }

Suppose each reader has two files, such as `User 1_fixations.csv` and
`User 1_all_gaze.csv`. The pattern below puts `User 1` in a new `participant`
column in both tables. It fills **Participant ID** if you left that mapping
empty. In the app, use **Extract IDs from file names or columns**.

Each named group in the regular expression becomes a column you can map.
By default, `derive=` reads the file names (`source_file`) for fixations and
raw gaze and skips a table if none of its names match. To apply a rule to
the Words table, specify `{"table": "words", "pattern": …}`.

??? example "Python and CLI"

    === "Python"

        ```python
        import scanpath_studio as sps

        pattern = r"(?P<participant>.+)_(fixations|all_gaze)$"
        words, fixations = sps.load_scanpath_data(
            fixations="exports/*_fixations.csv", derive=pattern
        )
        raw_gaze = sps.load_raw_gaze("exports/*_all_gaze.csv", derive=pattern)
        ```

    === "CLI"

        ```bash
        scanpath-studio render --fixations 'exports/*_fixations.csv' \
          --raw-gaze 'exports/*_all_gaze.csv' \
          --derive '(?P<participant>.+)_(fixations|all_gaze)$' --list-trials
        ```

    A rule can also be a dict: `{"split": "_"}` splits the names into
    `source_file_1`, `source_file_2`, …, and `"table"` (`"words"`,
    `"fixations"` or `"raw_gaze"`), `"column"` and `"lower": True` set which
    table and column it reads and whether to lowercase the values. A list of
    rules applies them in order. On the CLI, `--derive-split _` splits, and
    `--derive` takes a rule as JSON. A second dataset compared with the
    first takes its own rules: `derive=` in its own loads, and
    `--compare-derive` / `--compare-derive-split` beside `--compare-words`
    (`--compare-derive-c` for C's dataset, `-d` for D's). Share → Code writes
    the rules of each dataset that used **Extract IDs from file names or columns**.

### Add a dataset from a script

On your own computer, a script can add a dataset to the app's list. Use it to
prepare the tables in code and then look at them in the app. Start the app
afterwards and it opens on the new dataset. If the app is already open, reload
its browser tab right away: changes you make in it before the reload are not
saved.

=== "Python"

    ```python
    import scanpath_studio as sps

    sps.add_dataset(
        "Pilot 3",
        words="ia.csv",
        fixations="fixations.csv",
        canvas_size=(1920, 1080),
    )
    ```

=== "CLI"

    ```bash
    scanpath-studio add "Pilot 3" --words ia.csv --fixations fixations.csv --canvas 1920x1080
    ```

The tables load as `load_scanpath_data` loads them, and the dataset is saved
with your other [saved work](../../cli.md#cache). Adding again under the same
name is an error unless you pass `replace=True` (`--replace`). That swaps the
tables and keeps the dataset's annotations, metadata tables, share links,
description and recording setup, unless you give a new description or screen.
Without a screen size, the app uses one the data records, or estimates one from
the extent of the data. To set it later, use :material/edit: **Edit dataset**.
See [`add_dataset`][scanpath_studio.api.add_dataset] for every option.

Use `sps.app_link` to get a URL for a participant and trial. Pass the same
figure options you use with `plot_scanpath`. On the command line,
`scanpath-studio open` accepts figure flags from `render`, starts the app if
needed and opens the reading in your browser.

=== "Python"

    ```python
    url = sps.app_link("Pilot 3", "p07", "t12", show_heatmap=True)
    ```

=== "CLI"

    ```bash
    scanpath-studio open "Pilot 3" -p p07 -t t12 --heatmap
    ```

The link is the one :material/share: **Share** → **Link** writes for that view, so
settings it leaves out keep the values the app has. See
[`app_link`][scanpath_studio.api.app_link] and [`open`](../../cli.md#open).

Removing a dataset also deletes its saved annotations and metadata tables.
Export any notes you need first. For a dataset you added, use **Remove** in
Data Management, [`remove_dataset`][scanpath_studio.api.remove_dataset] in
Python or `scanpath-studio remove "Pilot 3"` on the command line.

### Annotations from a script { #annotations-from-a-script }

A script can also read and write the annotations on a dataset you added:
stars, tags and notes on trials, and flags and tags on fixations and words.
A quality-control script can tag the readings it flags, and
reviewers find them in the app with the tag filter. An analysis can read back
what the reviewers marked.

=== "Python"

    ```python
    import pandas as pd
    import scanpath_studio as sps

    flags = pd.DataFrame(
        {"participant_id": ["p01", "p02"], "trial_id": ["3", "7"], "tags": "Short"}
    )
    result = sps.write_annotations("Pilot 3", flags)
    print(result.unknown)  # readings the dataset does not have, left out

    marked = sps.read_annotations("Pilot 3")
    short_trials = marked[marked["tags"].map(lambda tags: "Short" in tags)]

    fixations = sps.read_annotations("Pilot 3", "fixations")  # or "words"
    ```

=== "CLI"

    ```bash
    scanpath-studio annotations import "Pilot 3" flags.csv
    scanpath-studio annotations export "Pilot 3" -o annotations.csv
    scanpath-studio annotations export "Pilot 3" --table fixations -o fixations.csv
    ```

Include `participant_id` and `trial_id` on every row. Use `screen_id` to
identify one screen of a trial. Choose a single type of annotation per table.

- **Trials** take `star`, `tags` or `note`.
- **Fixations** take `fixation_id` and `flagged` or `tags`. Include `eye`
  to distinguish the same fixation ID in the two eyes.
- **Words** take `word_id` and `flagged` or `tags`.

Without a screen or eye, the annotation applies to every matching item in
the trial. Separate multiple tags with semicolons in CSV. You can also use
the app’s exported `annotations.json`. If its format is newer, the import
preview and scripts warn you and read the fields they recognize.
By default, a script adds tags, updates any star, note or flag you supply,
and leaves blank fields unchanged. With `mode="replace"` (`--replace`), a
table replaces only annotations of its own type. An `annotations.json`
file replaces all three types.

For an imported dataset, the script lists and skips unknown readings,
fixations and words. It refuses replacement if none match. Reload an open
app tab to see the changes. See
[`write_annotations`][scanpath_studio.api.write_annotations] for every option.

## Manage datasets

Open **Current dataset → Overview** to check participant, trial and text
counts and the mean number of trials per participant. If counts look low,
check the trial filters in the Scanpath View. They also apply here.

Without a participant column, the count reads **Unknown** and there is no
per-participant average. Mean fixation and word counts each use only trials
with rows in the corresponding table. **Eye-tracking data** shows the row
and trial counts for each table.

Click a table name to jump to its rows. **Tables** shows fixations, words, raw
gaze samples, participants, trials and texts on one page. When you attach a
participant, trial or text metadata file, that table shows the complete file.

Without a text metadata file, **Texts** has one row per text: its readers, its
words (*# Words*, the text as most of its readers saw it), the mean of each word
feature over those words, and the text itself. *Mean word length (letters)* is
counted from the words: letters in any script, without punctuation or digits. A
feature your Words table brings, such as GPT-2 surprisal or word frequency, gets
its own mean. When the texts have more than one screen, **Screen** limits the
counts, the means and the text to one screen, such as the passage without the
question after it. `scanpath-studio texts` and
[`list_texts`][scanpath_studio.api.list_texts] write the same table:

```bash
scanpath-studio texts --sample --screen Paragraph -o texts.csv
```

**Annotations** lists the dataset’s annotations in three tables: **Trials**
(stars, tags and notes), **Fixations** and **Words** (flags and tags; to add
one, right-click a fixation or word in the figure). **Export** saves all of them
as one JSON file, or a table as CSV, and **Import** reads each of these files
back. A script can read and write them too; see
[Annotations from a script](#annotations-from-a-script).

To switch datasets, open **Dataset library**. Search by name or filter by
source, then click a dataset to open its overview. **Select dataset** lists the
datasets on this computer; the library also lists the
[public datasets](public-datasets.md) not downloaded yet. On a local install,
**On disk** shows the space each dataset takes, and :material/delete: deletes a
public dataset's downloaded files. Below the table, the library says whether your
work is saved for next time, and **Storage settings** sets where future downloads
go.

Use :material/edit: **Edit dataset** to change its name, column mapping,
recording setup or metadata, then click :material/check: **Save changes**.
To reuse another imported dataset's mapping, open the dataset you want to
change. Under **Data tables & column mapping**, select the other dataset
under **Copy from** and click **Copy column mapping**. Review the fields
before saving. The source dataset stays unchanged.

**Download setup file** saves the mapping, recording setup and character-box
merge, so you can apply them to similar data.

When you import files in the app, with `add_dataset` or with
`scanpath-studio add`, the app normally keeps a copy. **Edit dataset** can
then use columns you left out of the original mapping. **Save changes**
reads that copy with the new mapping, so editing the original file on disk
won’t change the saved data.

A local installation stores the copy compressed with the dataset. The online
app keeps it only for the session. Exports, Share links, generated code and
setup files omit the copy.

Without a source copy, the editor offers only the columns kept at import.
A copy may be missing for several reasons.

- An older version imported the dataset or saved the session without
  preserving source copies.
- The dataset is a drawn scanpath.
- A script supplied a table as a data frame or used a trial-screens manifest
  (`trial_screens_manifest` in Python).
- The app could not save the copy. For an upload, you can still use it
  until you reload the page. A scripted import has no copy in this case.
- The copy was removed or the editor found it damaged.

To recover an omitted column, first export any annotations you need. Import
the original files under a new dataset name, check the mapping and trial IDs,
then [import the annotations](../../tutorials/data-collection/check-a-session.md#5-save-the-review).
Remove the old dataset only after you check the result.

Excel imports use the first worksheet and show its name. ID columns preserve
literal labels such as `01` and `NA`. Leave a cell empty for a missing ID.
On restoring a pilot setup, the wizard names files whose headers or time
units differ from the saved mapping.

Under **Name → Dataset citation**, an upload can carry its title, authors or lab,
version, DOI, and preferred credit. An unpublished study can supply just its
preferred wording. Reopen **Edit dataset** to revise the credit. **Cite** and
the export bundle include these references alongside the software citation.
