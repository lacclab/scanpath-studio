# Column names

When you import a table, Scanpath Studio looks for a column for each field below and fills in the mapping. Check it on the import screen, and choose the column yourself where the name is not recognized.

- **Capital letters, separators and a unit in brackets at the end don't matter.** `Fixation point X [DACS px]` is read as `fixation_point_x`, and `IALeft` as `IA_LEFT`.
- **The order counts.** When a table has several of the names, the first one in the list is used.
- **A longer name can match too**, such as `AOI_LEFT` for `left`, when it is the only column in the table that could be meant.

The name in code style under each field is its key in a mapping you write yourself: `word_schema=`, `fixation_schema=` and `raw_gaze_schema=` in Python, and `--word-schema`, `--fixation-schema` and `--raw-gaze-schema` [on the command line](https://lacclab.github.io/scanpath-studio/dev/cli/#when-a-column-isnt-recognized).

A dataset needs at least one table of fixations, words or gaze samples. For units, missing values and how fixations without coordinates are placed, see [Files and units](https://lacclab.github.io/scanpath-studio/dev/guides/loading-data/#tables).

## Participants, trials, texts and screens

These fields are the same in the Fixations, Words and Raw gaze tables. A **Trial ID** can combine several columns. When an ID is only in the file names, [extract it](https://lacclab.github.io/scanpath-studio/dev/guides/loading-data/#ids-in-file-names) during import. Leave **Participant ID** empty in a Words table whose word boxes are the same for all readers.

| Field                                | Required | Recognized column names                                                                                                                                                                                                |
| ------------------------------------ | -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Participant ID `participant`         | No       | `participant_id`, `unique_participant_id`, `subject_id`, `participant`, `participant_name`, `recording_session_label`, `reader_id`, `user_id`, `recording_name`, `recording_id`, `subject_name`, `uniform_id`, `subid` |
| Trial ID `trial`                     | Yes      | `unique_trial_id`, `trial_id`, `unique_paragraph_id`, `paragraph_id`, `text_id`, `trial`, `trial_index`, `trial_number`, `presented_stimulus_name`, `media_name`, `stimulus`, `section_id`                             |
| Screen ID `screen_id`                | No       | `screen_id`, `part_id`, `page_id`, `screen`, `page`, `part`                                                                                                                                                            |
| Screen number `screen_index`         | No       | `screen_index`, `part_index`, `page_index`, `screen_order`, `page_number` *On the import screen for Raw gaze only; for the other tables, in Python and on the command line*                                            |
| Screen canvas width `canvas_width`   | No       | `canvas_width`, `screen_width`, `monitor_width` *Filled in automatically, not on the import screen*                                                                                                                    |
| Screen canvas height `canvas_height` | No       | `canvas_height`, `screen_height`, `monitor_height` *Filled in automatically, not on the import screen*                                                                                                                 |
| Text ID `text_id`                    | No       | `unique_paragraph_id`, `paragraph_id`, `unique_text_id`, `text_id`, `presented_stimulus_name`, `media_name`, `stimulus`, `item`, `item_id`                                                                             |

## Fixations

A Fixations table needs one of these sets: **X coordinate** and **Y coordinate**, or **Word ID**, which places each fixation at the center of its word. The names `timestamp` and `length` are recognized only as the whole column name, and **Event type** only when its values name eye events, such as `Fixation` or `Saccade`. **Screen timestamp** and **Screen-local fixation ID** are for trials shown over several screens: they start again on each screen.

| Field                                         | Required | Recognized column names                                                                                                                                                                                                                            |
| --------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| X coordinate `x`                              | One set  | `x`, `CURRENT_FIX_X`, `FPOGX`, `location_x`, `fixation_point_x`, `fixation_x`, `position_x`, `fixation_position_x`, `norm_pos_x`, `xs`                                                                                                             |
| Y coordinate `y`                              | One set  | `y`, `CURRENT_FIX_Y`, `FPOGY`, `location_y`, `fixation_point_y`, `fixation_y`, `position_y`, `fixation_position_y`, `norm_pos_y`, `ys`                                                                                                             |
| Duration (ms) `duration`                      | No       | `duration_ms`, `CURRENT_FIX_DURATION`, `CURRENT_FIX_LEN`, `duration`, `fixation_duration`, `fix_duration`, `eye_movement_event_duration`, `gaze_event_duration`, `FPOGD`, `dur`, `length` (beside `count_in_trial`, `start_time`)                  |
| Timestamp (ms) `timestamp`                    | No       | `timestamp_ms`, `CURRENT_FIX_START`, `CURRENT_FIX_START_TIME`, `CURRENT_FIX_TIME`, `CURRENT_FIX_ONSET`, `onset`, `fixation_start`, `event_start_trial_time`, `start_timestamp`, `recording_timestamp`, `FPOGS`, `start_time`, `start`, `timestamp` |
| Fixation ID `fixation_id`                     | No       | `fixation_id`, `CURRENT_FIX_INDEX`, `CURRENT_FIX_NUM`, `fixation_index`, `fix_index`, `eye_movement_type_index`, `FPOGID`, `count_in_trial`, `fixid`                                                                                               |
| Screen-local fixation ID `screen_fixation_id` | No       | `screen_fixation_id`, `screen_fixation_index`, `page_fixation_id`, `local_fixation_id` *Filled in automatically, not on the import screen*                                                                                                         |
| Event type `event_type`                       | No       | `eye_movement_type`, `category`, `eyemovementtype`                                                                                                                                                                                                 |
| Word ID `word_id`                             | One set  | `word_key`, `word_id`, `IA_ID`, `ia_index`, `CURRENT_FIX_INTEREST_AREA_ID`, `CURRENT_FIX_INTEREST_AREA_INDEX`, `word_index_in_text`, `word_index`, `word_idx`, `char_idx`, `ianum`                                                                 |
| Landing letter `landing_letter`               | No       | `landing_letter`, `landing_letter_index`                                                                                                                                                                                                           |
| Landing offset (px) `landing_offset`          | No       | `landing_offset`, `landing_offset_px`                                                                                                                                                                                                              |
| Screen timestamp `screen_timestamp`           | No       | `screen_timestamp_ms`, `screen_time_ms`, `page_timestamp_ms`, `local_timestamp_ms` *In Python and on the command line only*                                                                                                                        |

### Extra fixation columns

The import also recognizes these columns and lists them under **Extra fields to keep**. The app keeps only the tracked eye and the blink columns unless you pick the others; Python and the command line keep them all. Here the name has to match exactly, capital letters included. The outgoing saccade is the one that leaves the fixation, as recorded by the eye tracker. To draw it, see [Saccades](https://lacclab.github.io/scanpath-studio/dev/guides/scanpath-visualization/controls/#saccades).

| Field                                                                            | Required | Recognized column names                                      |
| -------------------------------------------------------------------------------- | -------- | ------------------------------------------------------------ |
| The study corrected which word or character the fixation counts for (true/false) | No       | `is_fixation_adjusted`                                       |
| Reading pass                                                                     | No       | `reread`, `pass_index`                                       |
| Saccade type                                                                     | No       | `NEXT_SAC_DIRECTION`, `saccade_type`                         |
| Saccade amplitude (px)                                                           | No       | `saccade_amplitude`                                          |
| Outgoing saccade: amplitude (°)                                                  | No       | `next_saccade_amplitude_deg`, `NEXT_SAC_AMPLITUDE`           |
| Incoming saccade: amplitude (°)                                                  | No       | `PREVIOUS_SAC_AMPLITUDE`                                     |
| Outgoing saccade: start X (px)                                                   | No       | `next_saccade_start_x`, `NEXT_SAC_START_X`                   |
| Outgoing saccade: start Y (px)                                                   | No       | `next_saccade_start_y`, `NEXT_SAC_START_Y`                   |
| Outgoing saccade: end X (px)                                                     | No       | `next_saccade_end_x`, `NEXT_SAC_END_X`                       |
| Outgoing saccade: end Y (px)                                                     | No       | `next_saccade_end_y`, `NEXT_SAC_END_Y`                       |
| Outgoing saccade: duration (ms)                                                  | No       | `next_saccade_duration_ms`, `NEXT_SAC_DURATION`              |
| Outgoing saccade: peak velocity (°/s)                                            | No       | `next_saccade_peak_velocity_deg_s`, `NEXT_SAC_PEAK_VELOCITY` |
| Tracked eye                                                                      | No       | `Eye L/R`, `EYE_TRACKED`, `EYE_USED`, `eye`                  |
| Blink (true/false)                                                               | No       | `BLINK`, `blink_flag`, `blink`, `is_blink`                   |
| Fixation right before a blink (true/false)                                       | No       | `blink_before`                                               |
| Fixation right after a blink (true/false)                                        | No       | `blink_after`                                                |
| Blink next to the fixation (`BEFORE`, `AFTER`, `BOTH` or `NONE`)                 | No       | `CURRENT_FIX_BLINK_AROUND`, `blink_around`                   |

## Words (interest areas)

A Words table needs one of these sets for the word boxes, in pixels: **Box x**, **Box y**, **Box width** and **Box height**, or **Box left**, **Box right**, **Box top** and **Box bottom**.

**Word order** also takes **Row order**, or any column with a distinct whole number for each word on the screen. The name `word_order` is recognized only in a table that has a `word_key` column, as in tables Scanpath Studio wrote. **AOI block** is used only when you [merge character boxes into word boxes](https://lacclab.github.io/scanpath-studio/dev/guides/loading-data/#tables), for screens whose numbering starts again in each block, such as a question and its answers.

| Field                   | Required | Recognized column names                                                                 |
| ----------------------- | -------- | --------------------------------------------------------------------------------------- |
| Word ID `word_id`       | Yes      | `word_key`, `word_id`, `IA_ID`, `ia_index`, `word_index`, `aoi`, `word_idx`, `char_idx` |
| Word order `word_order` | No       | `word_order`                                                                            |
| Word text `text`        | No       | `text`, `IA_LABEL`, `label`, `word`, `content`, `token`                                 |
| Line index `line`       | No       | `line_idx`, `line`, `line_index`, `IA_LINE_ID`                                          |
| AOI block `block`       | No       | None: choose the column yourself                                                        |
| Box x (top-left) `x`    | One set  | `x`, `left`, `top_left_x`                                                               |
| Box y (top-left) `y`    | One set  | `y`, `top`, `top_left_y`                                                                |
| Box width `width`       | One set  | `width`                                                                                 |
| Box height `height`     | One set  | `height`                                                                                |
| Box left `left`         | One set  | `IA_LEFT`, `left`, `start_x`, `top_left_x`                                              |
| Box right `right`       | One set  | `IA_RIGHT`, `right`, `end_x`                                                            |
| Box top `top`           | One set  | `IA_TOP`, `top`, `start_y`, `top_left_y`                                                |
| Box bottom `bottom`     | One set  | `IA_BOTTOM`, `bottom`, `end_y`                                                          |

### Reading measures

A Words table with one row per word and reading can bring these measures. Durations are in milliseconds and landing measures in letters. Skipped, regressed into and regressed out of are 0 or 1. See [Reading measures](https://lacclab.github.io/scanpath-studio/dev/guides/loading-data/#reading-measures) for how they are used. To keep other columns, such as word frequency or surprisal, pick them under **Extra fields to keep**.

| Field                                                                 | Required | Recognized column names                                                                                           |
| --------------------------------------------------------------------- | -------- | ----------------------------------------------------------------------------------------------------------------- |
| Total fixation duration (dwell time), ms `measure_tfd`                | No       | `IA_DWELL_TIME`, `total_fixation_duration_ms`, `total_fixation_duration`, `TFD`, `dwell_time`                     |
| First fixation duration, ms `measure_ffd`                             | No       | `IA_FIRST_FIXATION_DURATION`, `first_fixation_duration_ms`, `first_fixation_duration`, `FFD`, `first_fixation_ms` |
| First-pass reading time (gaze duration), ms `measure_fprt`            | No       | `IA_FIRST_RUN_DWELL_TIME`, `first_pass_gaze_duration_ms`, `first_pass_gaze_duration`, `gaze_duration`, `FPRT`     |
| Regression-path (go-past) duration, ms `measure_rpd`                  | No       | `IA_REGRESSION_PATH_DURATION`, `regression_path_duration_ms`, `regression_path_duration`, `go_past`, `RPD`        |
| Second-pass duration, ms `measure_second_pass`                        | No       | `IA_SECOND_RUN_DWELL_TIME`, `second_pass_duration_ms`, `second_pass_duration`                                     |
| Single-fixation duration, ms `measure_single_fix`                     | No       | `IA_SINGLE_FIXATION_DURATION`, `single_fixation_duration_ms`, `single_fixation_duration`, `SFD`                   |
| Number of fixations on the word `measure_nfix`                        | No       | `IA_FIXATION_COUNT`, `n_fixations`, `fixation_count`                                                              |
| Skipped in first pass (0/1) `measure_skip`                            | No       | `IA_SKIP`, `first_pass_skip_flag`, `skipped`, `skip_flag`                                                         |
| Regressed into (0/1) `measure_reg_in`                                 | No       | `IA_REGRESSION_IN`, `regression_in_flag`                                                                          |
| Regressed out of (0/1) `measure_reg_out`                              | No       | `IA_REGRESSION_OUT`, `regression_out_flag`                                                                        |
| Number of regressions into the word `measure_reg_in_count`            | No       | `IA_REGRESSION_IN_COUNT`, `regression_in_count`, `number_of_regressions_in`                                       |
| Initial landing position, letters `measure_landing_position`          | No       | `IA_FIRST_FIXATION_LANDING_POSITION`, `initial_landing_position`                                                  |
| Centered initial landing distance, letters `measure_landing_distance` | No       | `initial_landing_distance`, `landing_distance`                                                                    |

## Raw gaze

When a table has a column for each eye and one for their average, the average is used if it holds values, and otherwise the eye that was recorded. Pupil measurements keep the units of the eye tracker.

| Field                           | Required | Recognized column names                                                                                                                                                |
| ------------------------------- | -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Word ID `word_id`               | No       | `word_id`, `IA_ID`, `ia_index`, `CURRENT_FIX_INTEREST_AREA_ID`, `CURRENT_FIX_INTEREST_AREA_INDEX`, `word_index_in_text`, `word_index`, `word_idx`, `char_idx`, `ianum` |
| Word text `text`                | No       | `text`, `IA_LABEL`, `label`, `word`, `content`, `token`                                                                                                                |
| X coordinate `x`                | Yes      | `x`, `FPOGX`, `gaze_x`, `gaze_point_x`, `average_gaze_x`, `l_por_x`, `left_gaze_x`, `r_por_x`, `right_gaze_x`                                                          |
| Y coordinate `y`                | Yes      | `y`, `FPOGY`, `gaze_y`, `gaze_point_y`, `average_gaze_y`, `l_por_y`, `left_gaze_y`, `r_por_y`, `right_gaze_y`                                                          |
| Timestamp (ms) `timestamp`      | No       | `timestamp`, `time`, `ms`, `timestamp_ms`, `time_ms`, `recording_timestamp`                                                                                            |
| Tracked eye `eye`               | No       | `eye`, `EYE_TRACKED`, `EYE_USED`                                                                                                                                       |
| Pupil area `pupil_area`         | No       | `pupil_area`                                                                                                                                                           |
| Pupil diameter `pupil_diameter` | No       | `pupil_diameter`                                                                                                                                                       |

## Metadata tables

A participant, trial or text metadata table needs its own ID column and at least one more column, such as native language, condition or genre. A trial metadata table can also have a participant column, for rows that describe one reader's trial. Capital letters don't matter in these names, but separators do.

| Field                              | Required | Recognized column names                                                                                                                                                                                                                            |
| ---------------------------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Participants table: Participant ID | Yes      | `participant_id`, `unique_participant_id`, `subject_id`, `participant`, `participant_name`, `recording_session_label`, `reader_id`, `user_id`, `recording_name`, `recording_id`, `subject_name`, `uniform_id`, `subid`, `subject`, `reader`, `pid` |
| Trials table: Trial ID             | Yes      | `unique_trial_id`, `trial_id`, `unique_paragraph_id`, `paragraph_id`, `text_id`, `trial`, `trial_index`, `trial_number`, `presented_stimulus_name`, `media_name`, `stimulus`, `section_id`, `item_id`                                              |
| Texts table: Text ID               | Yes      | `unique_paragraph_id`, `paragraph_id`, `unique_text_id`, `text_id`, `presented_stimulus_name`, `media_name`, `stimulus`, `item`, `item_id`, `text`, `stimulus_id`                                                                                  |
