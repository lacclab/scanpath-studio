# The static visualizations figure's data

One participant's recording of one question screen from OneStop Eye Movements
(participant `l57_288`, `TRIAL_INDEX` 8, the Questions part): the word boxes and
fixations of the EyeLink Data Viewer reports, and the gaze samples of the
screen's interest period from the participant's ASC file. Coordinates are screen
pixels on a 2560 × 1440 screen; times are in ms from the trial's start.

The word boxes and fixations are the report rows of that trial, with the columns
renamed. The gaze samples were read with `extract_raw_gaze` from
`scanpath_studio/dataio/update_sample_data.py`. The figure's illustration mode panel
aligns the fixations with the lines of text and draws the saccades as arcs; the
other panels use the recorded positions.

The eye-tracking data are released under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and the question's text,
from OneStopQA, under
[CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). See
[NOTICE](../../NOTICE) for the citation.
