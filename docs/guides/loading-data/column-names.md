---
title: "Column names"
description: "Every field Scanpath Studio maps from fixation, word, raw gaze and metadata tables, whether it is required, and the column names it recognizes on import."
---

# Column names

When you import a table, Scanpath Studio looks for a column for each field below
and fills in the mapping. Check it on the import screen, and choose the column
yourself where the name is not recognized.

- **Capital letters, separators and a unit in brackets at the end don't
  matter.** `Fixation point X [DACS px]` is read as `fixation_point_x`, and `IALeft`
  as `IA_LEFT`.
- **The order counts.** When a table has several of the names, the first one in
  the list is used.
- **A longer name can match too**, such as `AOI_LEFT` for `left`, when it is the
  only column in the table that could be meant.

The name in code style under each field is its key in a mapping you write
yourself: `word_schema=`, `fixation_schema=` and `raw_gaze_schema=` in Python, and
`--word-schema`, `--fixation-schema` and `--raw-gaze-schema`
[on the command line](../../cli.md#when-a-column-isnt-recognized).

A dataset needs at least one table of fixations, words or gaze samples. For
units, missing values and how fixations without coordinates are placed, see
[Files and units](index.md#tables).

## Participants, trials, texts and screens { #identifiers }

These fields are the same in the Fixations, Words and Raw gaze tables. A
**Trial ID** can combine several columns. When an ID is only in the file names,
[extract it](index.md#ids-in-file-names) during import. Leave **Participant ID**
empty in a Words table whose word boxes are the same for all readers.

```python exec="true"
from docs_support import column_names_table

print(column_names_table("shared"))
```

## Fixations { #fixations }

A Fixations table needs one of these sets: **X coordinate** and **Y
coordinate**, or **Word ID**, which places each fixation at the center of its
word. The names `timestamp` and `length` are recognized only as the whole column
name, and **Event type** only when its values name eye events, such as
`Fixation` or `Saccade`. **Screen timestamp** and **Screen-local fixation ID** are for trials shown
over several screens: they start again on each screen.

```python exec="true"
from docs_support import column_names_table

print(column_names_table("fixations"))
```

### Extra fixation columns { #extra-fixation-columns }

The import also recognizes these columns and lists them under **Extra fields to
keep**. The app keeps only the tracked eye and the blink columns unless you pick
the others; Python and the command line keep them all. Here the name has to
match exactly, capital letters included. The outgoing saccade is the one that leaves the fixation, as
recorded by the eye tracker. To draw it, see
[Saccades](../scanpath-visualization/controls.md#saccades).

```python exec="true"
from docs_support import column_names_table

print(column_names_table("extra_fixations"))
```

## Words (interest areas) { #words }

A Words table needs one of these sets for the word boxes, in pixels: **Box x**,
**Box y**, **Box width** and **Box height**, or **Box left**, **Box right**,
**Box top** and **Box bottom**.

**Word order** also takes **Row order**, or any column with a distinct whole
number for each word on the screen. The name `word_order` is recognized only in
a table that has a `word_key` column, as in tables Scanpath Studio wrote.
**AOI block** is used only when you
[merge character boxes into word boxes](index.md#tables), for screens whose
numbering starts again in each block, such as a question and its answers.

```python exec="true"
from docs_support import column_names_table

print(column_names_table("words"))
```

### Reading measures { #reading-measures }

A Words table with one row per word and reading can bring these measures.
Durations are in milliseconds and landing measures in letters. Skipped,
regressed into and regressed out of are 0 or 1. See [Reading measures](index.md#reading-measures) for
how they are used. To keep other columns, such as word frequency or surprisal,
pick them under **Extra fields to keep**.

```python exec="true"
from docs_support import column_names_table

print(column_names_table("measures"))
```

## Raw gaze { #raw-gaze }

When a table has a column for each eye and one for their average, the average is
used if it holds values, and otherwise the eye that was recorded. Pupil
measurements keep the units of the eye tracker.

```python exec="true"
from docs_support import column_names_table

print(column_names_table("raw_gaze"))
```

## Metadata tables { #metadata }

A participant, trial or text metadata table needs its own ID column and at least
one more column, such as native language, condition or genre. A trial metadata
table can also have a participant column, for rows that describe one reader's
trial. Capital letters don't matter in these names, but separators do.

```python exec="true"
from docs_support import column_names_table

print(column_names_table("metadata"))
```
