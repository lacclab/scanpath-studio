"""Compare the text Scanpath Studio draws with the images shown to participants.

Reproduces the text comparison in the manuscript's Technical Validation section, on
the paragraph screens of the 36 OneStop trials of the sample data. For every trial,
the script

1. draws only the text of the paragraph with Scanpath Studio and saves it as an image
   of the same size as the participants' screen,
2. takes the brightness of every pixel, from 0 (black) to 1 (white), in this image and
   in the experiment's image of the same paragraph,
3. computes the mean absolute difference between the two, over all pixels.

For scale, it also compares every drawn text with the images of the other paragraphs.

Run from the repo root (about a minute), on a computer that has the experiment's font,
Lucida Sans Typewriter. Without it, the text is drawn in another font and the numbers
are wrong. The drawn images stay in OUTPUT:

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


def shown_text(path: str, x: float, y: float) -> np.ndarray:
    """The experiment's image of a paragraph, at its place on the white screen."""
    screen = Image.new("RGB", (WIDTH, HEIGHT), "white")
    with Image.open(SAMPLE_DATA / path) as image:
        screen.paste(image.convert("RGB"), (int(x), int(y)))
    return brightness(screen)


def drawn_text(data: sps.ScanpathData, participant: str, trial: str) -> np.ndarray:
    """The same paragraph drawn by Scanpath Studio, with everything but text hidden."""
    figure = sps.plot_scanpath(
        data.words,
        data.fixations,
        participant=participant,
        trial=trial,
        screen="Paragraph",
        canvas_size=(WIDTH, HEIGHT),
        show_words=False,  # the boxes around the words, not their text
        show_fixations=False,
        show_saccades=False,
        show_plot_frame=False,
    )
    path = OUTPUT / f"{trial}.png"
    # The figure is smaller than the screen, so enlarge it, text included.
    sps.save_figure(figure, path, scale=WIDTH / figure.layout.width)
    with Image.open(path) as image:
        assert image.size == (WIDTH, HEIGHT), "the image has the screen's size"
        return brightness(image)


def difference(shown: np.ndarray, drawn: np.ndarray) -> float:
    """The mean absolute difference in brightness, over all pixels."""
    return float(np.abs(shown - drawn).mean())


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    data = sps.load_sample_data()
    words = pd.read_csv(SAMPLE_DATA / "ia.csv")
    # Every word of a trial names the trial's image and its place on the screen.
    trials = words[words["part"] == "Paragraph"].drop_duplicates("unique_trial_id")
    places = trials[["image_path", "image_x", "image_y"]].drop_duplicates()
    shown = {
        path: shown_text(path, x, y) for path, x, y in places.itertuples(index=False)
    }

    same_paragraph, other_paragraphs = [], []
    columns = ["participant_id", "unique_trial_id", "image_path"]
    for participant, trial, path in trials[columns].itertuples(index=False):
        drawn = drawn_text(data, participant, trial)
        for shown_path, image in shown.items():
            result = same_paragraph if shown_path == path else other_paragraphs
            result.append(difference(image, drawn))

    print(f"{len(trials)} paragraph screens, {len(shown)} paragraphs")
    print("Mean difference in brightness, from white (0%) to black (100%)")
    print(f"  with the image of the same paragraph: {np.mean(same_paragraph):.1%}")
    print(f"  with images of other paragraphs: {np.mean(other_paragraphs):.1%}")


if __name__ == "__main__":
    main()
