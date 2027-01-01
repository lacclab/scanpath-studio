---
description: "Answers to common questions about Scanpath Studio: fixations that do not line up with the text, wrongly detected columns, reading measures, export, privacy and citing."
---

# FAQ

## Loading data

### The fixations don't line up with the text

Words and fixations must use the same pixel coordinates and share trial IDs.
If the fixations are shifted, mirrored or scaled relative to the words, check
that both tables use the same origin, units and offsets. Correct any coordinate
differences before importing the tables
([What your data needs → Files and units](guides/loading-data/index.md#tables)).

If the fixations sit on the words but the figure is framed or sized wrongly,
set the screen resolution of the monitor used in the experiment. Open
:material/database: **Data Management** → **Current dataset** → :material/edit:
**Edit dataset** → **Recording setup** and choose **Screen** → **I know it**.
*Estimate from my data* gives only a lower bound.

### The text is too big or too small

The text is drawn to scale from the word boxes and the recording screen size.
Set the real resolution first (see above). Each public dataset opens at the
default size listed under
[Public datasets](guides/loading-data/public-datasets.md). In Python you pass
the screen as `canvas_size=(width, height)`. If the text is still off, set the
line spacing under **Recording setup** → **Text size** → **Fit to word boxes**,
or `line_spacing=` in Python. Line spacing is the distance between lines, in
font sizes.

### The text doesn't look like my stimulus

Set the font, and the text and background colors, under **Recording setup** →
**Font** and **Colors**. The app draws all words in one font and one color, and
only words in the Words table. For anything more complex, show the
[stimulus images](guides/loading-data/index.md#add-your-own-data) under the
scanpath instead.

### A column was detected wrongly

For an imported dataset, open :material/database: **Data Management** →
**Current dataset** → :material/edit: **Edit dataset** → **Data tables & column mapping**.
Choose the correct column. If **What Save changes will do** appears,
review the preview before clicking **Save changes**. In Python, pass
`word_schema` or `fixation_schema` to
[`load_scanpath_data`][scanpath_studio.api.load_scanpath_data].

### Can I load only one table?

Yes. A Words table can show the text and any reading measures you mapped.
A Fixations table with X and Y positions can show the scanpath on its own.
A Raw gaze table can show the recorded samples. To draw fixations over
words, load both tables with matching trial IDs. If a trial appears in
only one table, you can still select it and see the available layers.

### Can I open public datasets online?

No. The online demo doesn't download datasets; its **Dataset library** lists
them as *Opens in the desktop app*. In the desktop app or a pip install, each
[public dataset](guides/loading-data/public-datasets.md) downloads once, with
one click, and stays on your computer.

### My zip file is refused as too large

The app limits how far a `.zip` may decompress: 32 GB per file and 64 GB in
total. The error names the setting that raises the limit, for example
`SCANPATH_ZIP_MAX_MEMBER_GB=64 scanpath-studio`.

## Results

### Does the app compute reading measures?

No. Corpus Analysis and Export use the
[reading measures](guides/loading-data/index.md#reading-measures) you map
in the Words table, as your eye-tracking software defines them. If the word
report includes these measures, choose **Map reading measures** when prompted.
If you imported only fixations or gaze samples, choose **Add a Words table**
on an editable dataset.

### Does :material/filter_list: Filters & highlights change my data?

No. **Filters & highlights** changes which fixations and saccades the figure
shows. Your tables and measures stay the same. To exclude whole trials from
an analysis, use :material/filter_alt: beside **Select trial** in **Full** mode.

## Export and sharing

### Image or video export fails { #export-fails }

For an immediate download, choose **HTML** under **Current figure**. For a
still figure, you can also choose **PNG** or **SVG**. Your browser can save
these without a separate browser installation on the computer running the app.

PDF, TIFF, GIF and MP4 exports, static images from Python or the CLI, and
bundles with static images or videos need Chrome, Chromium or Edge where
Scanpath Studio runs. With a Python installation, you can run
`plotly_get_chrome -y` once.

### Can someone else open my share link?

Yes. A link identifies the dataset and view. It contains no recordings.
A `localhost` link needs Scanpath Studio running at the same address on the
recipient’s computer.

**Sample data** opens online or prompts the recipient to download it once
on an installed copy (about 13 MB). For a **public dataset**, the recipient
needs its files on their computer.

For **imported data**, ask the recipient to import the same tables under
the dataset name in the link, use the same column mapping and reopen the
link. To share just the interactive figure, send a self-contained HTML export.

## Privacy and storage

### Where does my data go?

When you run Scanpath Studio locally or as the desktop app, your data stays on
your computer. There are no accounts, and `scanpath-studio` and the desktop app
send no usage statistics. The online demo runs on Streamlit Community Cloud,
whose page around the app has its own analytics
([privacy policy](https://streamlit.io/privacy-policy)).
See [Your data](about.md#your-data) for what a local install saves, where,
and how to clear it.

### Can I share a figure without showing the text?

Yes. In **Full**, open :material/article: **Stimulus** → **Text** and turn on
**Redact**. Blocks replace the words while preserving the layout. Turn off
**Stimulus image** if it shows the original text. For HTML, review **Figure**
→ **Hover fields** and remove any other columns that reveal the text.

Use `render --redact-text` on the command line or `redact_text=True` in
Python. Redaction affects the figure. Exported tables still contain the words.

### Will a refresh lose my work?

Local and desktop installs normally save your datasets and settings between visits.
Open :material/database: **Data Management** → **Dataset library** to
check whether saving is on. The online demo keeps uploads only for the current
session. Before refreshing, [export your annotations and settings](guides/scanpath-visualization/index.md#back-up-your-work).

If the files of one saved dataset go missing or are damaged, the rest of the
session still comes back. The app names the dataset it could not restore,
keeps that saved copy unchanged, and offers **Retry** and **Remove saved
copy**. Saved metadata tables that can't be read are kept the same way. If the
whole saved copy can't be read, the app opens without it and stops saving over
it until you retry or clear it.

If two tabs use the same local recovery folder, edits to different trial
annotations can be saved together. When a save would overwrite newer work,
the older tab shows a warning and keeps your edits open. Copy or export them
before reloading that tab. To save your notes, open **Data Management →
Current dataset → Annotations** for the dataset and download the JSON file.

### How do I stop saving, or delete what is saved?

To turn off session saving for one launch, run `scanpath-studio run --no-persist`.
This leaves earlier saves in place. To delete a saved session, open
:material/database: **Data Management** → **Dataset library** →
**Storage settings** → **Clear saved session…**, or close the app and run
`scanpath-studio cache --clear`.

Downloaded public datasets stay on disk. To delete one, use the
:material/delete: button in its **Dataset library** row. See
[Your data](about.md#your-data) and [Recovery cache](cli.md#cache).

## Help and versions

### Where do I ask a question, report a bug or send feedback?

:material/help: **Help** → **Troubleshooting & feedback** has short answers
in the app. To contact the project, [ask a question in Q&A](https://github.com/lacclab/scanpath-studio/discussions/categories/q-a),
[report a bug](https://github.com/lacclab/scanpath-studio/issues/new?template=bug_report.md),
or [suggest an improvement in Ideas](https://github.com/lacclab/scanpath-studio/discussions/new?category=ideas).
**Report a bug** gives you the version and system details to copy. In a
terminal, `scanpath-studio --version` prints the version.

### How do I update Scanpath Studio? { #updating }

In a local install or the desktop app, open :material/help: **Help** →
:material/info: **About & citation** → **App details** → :material/update: **Check for updates**.
In the desktop app, choose
**Update & restart**. For a Python install, run:

```bash
pip install -U scanpath-studio
```

### Will my links, settings and scripts work after an update?

Not necessarily. Until version 1.0, any release may change the app, its share
links and saved settings, the Python API and the CLI. The
[changelog](https://github.com/lacclab/scanpath-studio/blob/main/CHANGELOG.md)
lists the changes in each release. To reproduce a result, note the version you
used and install that one: `pip install scanpath-studio==<version>`.

## Citing

### How do I cite Scanpath Studio?

See [Cite Scanpath Studio](about.md#cite-scanpath-studio) for BibTeX and APA
entries, and [Sample data](about.md#sample-data) for the sample data's
source. In the app, :material/format_quote: **Cite** on the **Export** tab gives
the same entries, and every exported file carries the citation in its metadata
([Cite what you export](guides/exporting/index.md#cite)).
