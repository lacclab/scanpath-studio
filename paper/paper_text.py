"""Compare the text Scanpath Studio draws with the images shown to participants.

Reproduces the text comparison in the manuscript's Technical Validation section, on
the paragraph screens of the 36 OneStop trials of the sample data. For every trial,
the script

1. loads the image of the paragraph that the participant saw,
2. draws the text of the same paragraph with Scanpath Studio, at the same size,
3. compares the two images pixel by pixel, with two measures:
   - the F-measure of the text pixels, which are those closer to black than to white:
     1 if both images have the same text pixels, 0 if they share none. The background,
     which is most of a screen, doesn't count.
   - the mean absolute difference in brightness over all pixels, where 0 is no
     difference and 1 is the difference between black and white.

For scale, it also compares every drawn text with the images of the other paragraphs.

Run from the repo root (one to two minutes), on a computer that has the experiment's
font, Lucida Sans Typewriter. Without it, the text is drawn in another font and the
numbers are wrong: the F-measure for the same paragraph is 0.949 with the font, and was
0.846 on a computer without it. The drawn images stay in OUTPUT:

    uv run python paper/paper_text.py
"""

from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image

import scanpath_studio as sps

SAMPLE_DATA = Path(sps.__file__).parent / "sample_data"
OUTPUT = Path("paper/figures/text")
WIDTH, HEIGHT = 2560, 1440  # the participants' screen, in pixels


def brightness(image: Image.Image) -> np.ndarray:
    """The brightness of every pixel, from 0 (black) to 1 (white)."""
    return np.asarray(image.convert("L"), dtype=np.float32) / 255


def load_shown_text(path: str, x: float, y: float) -> np.ndarray:
    """The screen a participant saw: the paragraph's image at (x, y) on white."""
    screen = Image.new("RGB", (WIDTH, HEIGHT), "white")
    with Image.open(SAMPLE_DATA / path) as image:
        screen.paste(image.convert("RGB"), (int(x), int(y)))
    return brightness(screen)


def draw_text(data: sps.ScanpathData, participant: str, trial: str) -> np.ndarray:
    """The same screen drawn by Scanpath Studio, with everything but text hidden."""
    figure = sps.plot_scanpath(
        data.words,
        data.fixations,
        participant=participant,
        trial=trial,
        screen="Paragraph",
        canvas_size=(WIDTH, HEIGHT),
        show_word_labels=True,  # the text
        show_words=False,  # the boxes around the words
        show_fixations=False,
        show_saccades=False,
        show_plot_frame=False,
    )
    path = OUTPUT / f"{trial}.png"
    # A figure measures 960 x 540 units, with its text sized to match. This scale draws
    # it with one pixel for every pixel of the screen, and the text at its exact size.
    sps.save_figure(figure, path, scale=WIDTH / figure.layout.width)
    with Image.open(path) as image:
        assert image.size == (WIDTH, HEIGHT), "the image has the screen's size"
        return brightness(image)


def f_measure(shown: np.ndarray, drawn: np.ndarray) -> float:
    """How well the text pixels of the two images match, from 0 to 1.

    This is the harmonic mean of precision (how much of the drawn text was shown) and
    recall (how much of the shown text was drawn), written without the two fractions.
    """
    shown_text = shown < 0.5  # closer to black (0) than to white (1)
    drawn_text = drawn < 0.5
    shared = (shown_text & drawn_text).sum()
    return float(2 * shared / (shown_text.sum() + drawn_text.sum()))


def brightness_difference(shown: np.ndarray, drawn: np.ndarray) -> float:
    """The mean absolute difference in brightness over all pixels, from 0 to 1."""
    return float(np.abs(shown - drawn).mean())


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    data = sps.load_sample_data()

    # The report has one row per word. All rows of a trial name the same image.
    words = pd.read_csv(SAMPLE_DATA / "ia.csv")
    trials = words[words["part"] == "Paragraph"].drop_duplicates("unique_trial_id")
    paragraphs = trials.drop_duplicates("image_path")
    shown_texts = {
        paragraph.image_path: load_shown_text(
            paragraph.image_path, paragraph.image_x, paragraph.image_y
        )
        for paragraph in paragraphs.itertuples()
    }

    results = []
    for trial in trials.itertuples():
        drawn = draw_text(data, trial.participant_id, trial.unique_trial_id)
        for image_path, shown in shown_texts.items():
            same = image_path == trial.image_path
            results.append(
                {
                    "compared with": "same paragraph" if same else "other paragraphs",
                    "F-measure": f_measure(shown, drawn),
                    "brightness difference": brightness_difference(shown, drawn),
                }
            )

    print(f"{len(trials)} paragraph screens, {len(paragraphs)} paragraphs. Means:")
    print(pd.DataFrame(results).groupby("compared with").mean().round(3))


if __name__ == "__main__":
    main()
