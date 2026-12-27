"""Compare the text Scanpath Studio draws with the images shown to participants.

Reproduces the text comparison in the manuscript's Technical Validation section, on
the paragraph screens of the 36 OneStop trials of the sample data. For every trial,
the script

1. loads the image of the paragraph that the participant saw,
2. draws the text of the same paragraph with Scanpath Studio, at the same size,
3. finds the text pixels of both images, which are all the pixels that aren't white,
4. compares them with three measures, all from 0 to 1:
   - recall: the share of the shown text pixels that are also drawn,
   - precision: the share of the drawn text pixels that were also shown,
   - F-measure: the harmonic mean of the two. It is 1 if both images have the same text
     pixels, and 0 if they have none in common.

For scale, it also compares every drawn text with the images of the other paragraphs.

Run from the repo root (about five minutes), on a computer that has the experiment's
font, Lucida Sans Typewriter. Without it, the text is drawn in another font and the
numbers are wrong. The drawn images stay in OUTPUT:

    uv run --with scikit-learn python paper/paper_text.py
"""

from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image
from sklearn.metrics import precision_recall_fscore_support

import scanpath_studio as sps

SAMPLE_DATA = Path(sps.__file__).parent / "sample_data"
OUTPUT = Path("paper/figures/text")
WIDTH, HEIGHT = 2560, 1440  # the participants' screen, in pixels
WHITE = 255


def text_pixels(image: Image.Image) -> np.ndarray:
    """Which pixels belong to the text: True for every pixel that isn't white."""
    return np.asarray(image.convert("L")) < WHITE


def load_shown_text(path: str, x: int, y: int) -> np.ndarray:
    """The text pixels of the screen a participant saw.

    The image of a paragraph covers only the part of the screen around the text, so it
    is placed on a white screen, at the position (x, y) where the experiment showed it.
    """
    screen = Image.new("RGB", (WIDTH, HEIGHT), "white")
    with Image.open(SAMPLE_DATA / path) as image:
        screen.paste(image, (x, y))
    return text_pixels(screen)


def draw_text(data: sps.ScanpathData, participant: str, trial: str) -> np.ndarray:
    """The text pixels of the same screen drawn by Scanpath Studio."""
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
    # Figures are laid out 960 pixels wide, to fit on a display. Saving this one with
    # 2560 / 960 times as many pixels draws it, text included, at the screen's size.
    sps.save_figure(figure, path, scale=WIDTH / figure.layout.width)
    with Image.open(path) as image:
        assert image.size == (WIDTH, HEIGHT), "the image has the screen's size"
        return text_pixels(image)


def compare(shown: np.ndarray, drawn: np.ndarray) -> dict[str, float]:
    """How well the text pixels of the two images match."""
    precision, recall, f_measure, _ = precision_recall_fscore_support(
        shown.ravel(), drawn.ravel(), average="binary", zero_division=0
    )
    return {"F-measure": f_measure, "precision": precision, "recall": recall}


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
            compared_with = "same paragraph" if same else "other paragraphs"
            results.append({"compared with": compared_with, **compare(shown, drawn)})

    print(f"{len(trials)} paragraph screens, {len(paragraphs)} paragraphs. Means:")
    print(pd.DataFrame(results).groupby("compared with").mean().round(3))


if __name__ == "__main__":
    main()
