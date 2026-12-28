# Four OneStop questions

The data of the overview figure's analysis panels (`paper/paper_fig_overview.py`),
with two recipes that open them in Corpus Analysis.

Four question screens from OneStop Eye Movements, each read by 40 of 60
participants: the word boxes and fixations of the EyeLink Data Viewer reports
(the Questions part). The columns are renamed, and `trial_id`, `text_id` and
`screen_id` are replaced with short names. Coordinates are screen pixels
on a 2560 × 1440 screen, `total_fixation_duration_ms` is the report's
`IA_DWELL_TIME`, and fixation times are the report's `CURRENT_FIX_START`.

The questions are the ones participant `l57_288` answered on paragraphs 3 to 6
of article 2 in batch 1. Only first readings are kept (`repeated_reading_trial`
is False). The original id is the batch, article and paragraph.

| `text_id` | Original id | Words | Question |
| --- | --- | --- | --- |
| Text 1 | `1_2_3` | 11 | What is the normal response of reward circuits in children's brains? |
| Text 2 | `1_2_4` | 8 | What does Pelphrey think about buying oxytocin online? |
| Text 3 | `1_2_5` | 15 | What is one of the reasons scientists are uncertain about using oxytocin in real life? |
| Text 4 | `1_2_6` | 21 | According to Frith, what would be the crucial piece of evidence needed for showing oxytocin is a valuable treatment for autism? |

Text 4 is the question in [`static_views/`](../static_views/README.md).
`question_preview` is True for the 20 participants per question who saw it
before the passage and False for the 20 who did not.

## Recipes

| View | Recipe |
| --- | --- |
| Texts → Total fixation duration, Spread set to SD | `recipes/by_text.json` |
| Groups → Overlaid word profiles, Text 4, grouped by `question_preview`, spread set to SD | `recipes/two_groups.json` |

The error bars span one sample standard deviation on either side of the mean
across a text's 40 readers. The bands show the same at each word within each
group of 20 readers. The vertical axis starts at zero, so the plot omits the
portions of the bands below zero.

Rerun one and draw its chart:
`scanpath-studio recipe recipes/two_groups.json --words words.csv --fixations fixations.csv -o two_groups.csv --figure two_groups.pdf`.

## License

The eye-tracking data are released under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and the questions'
text, from OneStopQA, under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). See
[NOTICE](../../NOTICE) for the citation.
