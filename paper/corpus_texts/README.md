# The corpus analysis figure's data and recipes

Four question screens from OneStop Eye Movements, each read by 40 of 60
participants: the word boxes and fixations of the EyeLink Data Viewer reports
(the Questions part), with the columns renamed. Coordinates are screen pixels
on a 2560 × 1440 screen, `total_fixation_duration_ms` is the report's
`IA_DWELL_TIME`, and fixation times are the report's `CURRENT_FIX_START`.

The questions are the ones participant `l57_288` answered on paragraphs 3 to 6
of article 2 in batch 1. Only first readings are kept (`repeated_reading_trial`
is False).

| `text_id` | Paragraph | Words | Question |
| --- | --- | --- | --- |
| Text 1 | 3 | 11 | What is the normal response of reward circuits in children's brains? |
| Text 2 | 4 | 8 | What does Pelphrey think about buying oxytocin online? |
| Text 3 | 5 | 15 | What is one of the reasons scientists are uncertain about using oxytocin in real life? |
| Text 4 | 6 | 21 | According to Frith, what would be the crucial piece of evidence needed for showing oxytocin is a valuable treatment for autism? |

Text 4 is the question in [`static_views/`](../static_views/README.md).
`question_preview` is True for the 20 participants per question who saw it
before the passage and False for the 20 who did not.

## Recipes

| Panel | View | Recipe |
| --- | --- | --- |
| (a) | Texts → Total fixation duration, Spread set to SD | `recipes/by_text.json` |
| (b) | Groups → Overlaid word profiles, Text 4, grouped by `question_preview`, spread set to SD | `recipes/two_groups.json` |

Rerun one and draw its chart:
`scanpath-studio recipe recipes/two_groups.json --words words.csv --fixations fixations.csv -o two_groups.csv --figure two_groups.pdf`.
`paper/paper_fig_corpus_features.py` draws all six panels.

## License

The eye-tracking data are released under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and the questions'
text, from OneStopQA, under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). See
[NOTICE](../../NOTICE) for the citation.
