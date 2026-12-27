"""The bundled demo's screens: old links and files, and the builder's draw lists."""

from __future__ import annotations

import json

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from scanpath_studio.dataio.update_sample_data import (
    DrawnImage,
    DrawnScreen,
    compose_screen,
    match_screens,
    read_draw_list,
)
from tests.conftest import APP_SCRIPT, editor_key

# l37_273's reading of 2_2_2_Adv: 7 fixations on its question preview, then
# the paragraph's 92, numbered 8-99 over the whole trial.
READER, TRIAL = "l37_273", "l37_273_2_2_2_Adv"


def _open(**params: str) -> AppTest:
    """The app opened on a link, and run once more: the link stays in the
    address, and a second run must not move what the first one restored."""
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params["ui"] = "full"
    for key, value in params.items():
        at.query_params[key] = value
    at.run()
    at.run()
    assert not at.exception, at.exception
    return at


def test_the_demo_opens_on_the_paragraph_and_keeps_a_screen_the_reader_picks():
    at = _open()
    assert at.session_state["single_screen_id"] == "Paragraph"
    at.session_state["single_screen_id"] = "Title"
    at.run()
    assert at.session_state["single_screen_id"] == "Title"


def test_a_demo_comparison_opens_b_on_its_paragraph():
    at = _open()
    at.toggle(key=editor_key(at, "single_compare_toggle")).set_value(True).run()
    assert not at.exception, at.exception
    assert at.session_state["single_compare_screen_id"] == "Paragraph"


def test_a_demo_link_naming_no_screen_opens_the_paragraph_on_the_same_fixations():
    """A link Share wrote for the demo before it had several screens names no
    screen; it meant the paragraph, and its window counted the paragraph's
    fixations alone."""
    at = _open(source="demo", participant=READER, trial_id=TRIAL, fix_range="3,10")
    assert at.session_state["single_screen_id"] == "Paragraph"
    assert tuple(at.session_state["single_fix_range"]) == (10, 17)


# l7_183's reading of the same paragraph: 11 question-preview fixations first.
READER_B, TRIAL_B = "l7_183", "l7_183_2_2_2_Adv"


@pytest.mark.parametrize(
    "windows",
    [
        {"fix_range": "3,10", "cmp_b_fix_range": "3,10"},
        {"v": "2", "fixation_index_range": "3,10", "fixation_index_range_b": "3,10"},
    ],
)
def test_a_demo_compare_link_naming_no_screens_opens_both_paragraphs(windows):
    at = _open(
        source="demo",
        participant=READER,
        trial_id=TRIAL,
        compare=f"{READER_B}:{TRIAL_B}",
        **windows,
    )
    assert at.session_state["single_screen_id"] == "Paragraph"
    assert tuple(at.session_state["single_fix_range"]) == (10, 17)
    assert at.session_state["single_compare_screen_id"] == "Paragraph"
    assert tuple(at.session_state["single_compare_fix_range"]) == (14, 21)


def test_an_invalid_legacy_window_keeps_each_existing_window():
    at = AppTest.from_file(APP_SCRIPT, default_timeout=180)
    at.query_params.update(
        ui="full",
        source="demo",
        participant=READER,
        trial_id=TRIAL,
        fix_range="0,3",
        compare=f"{READER_B}:{TRIAL_B}",
        cmp_b_fix_range="1.5,2",
    )
    for key, window in (
        ("single_fix_range", (10, 17)),
        ("single_compare_fix_range", (14, 21)),
    ):
        at.session_state[key] = window
        at.session_state[f"{key}_user_set"] = True
    at.run().run()
    assert not at.exception, at.exception
    assert tuple(at.session_state["single_fix_range"]) == (10, 17)
    assert tuple(at.session_state["single_compare_fix_range"]) == (14, 21)


def test_a_compare_link_naming_no_dataset_opens_b_like_a():
    """With no `source`, the link opens the demo, B in A's dataset with it."""
    at = _open(participant=READER, trial_id=TRIAL, compare=f"{READER_B}:{TRIAL_B}")
    assert at.session_state["single_screen_id"] == "Paragraph"
    assert at.session_state["single_compare_screen_id"] == "Paragraph"


def _restore_file(config: dict) -> AppTest:
    from tests.wire_golden import _Upload

    at = _open()
    at.session_state["plot_config_upload"] = _Upload(json.dumps(config).encode())
    at.run()
    at.run()  # the rerun the next click would cause
    assert not at.exception, at.exception
    return at


def test_a_demo_settings_file_naming_no_screens_opens_both_paragraphs():
    from tests.wire_golden import write_settings_file

    config = write_settings_file(
        f"source=demo&participant={READER}&trial_id={TRIAL}&screen=Paragraph"
        f"&compare={READER_B}:{TRIAL_B}&cmp_screen=Paragraph"
    )
    selection = config["selection"]
    compare = selection["compared"][0]
    assert compare["screen_id"] == selection["screen_id"] == "Paragraph"
    # The file as a release whose demo held only paragraphs wrote it.
    for saved in (selection, compare):
        del saved["screen_id"]
        saved["fixation_window"] = [3, 10]
    at = _restore_file(config)
    assert at.session_state["single_screen_id"] == "Paragraph"
    assert tuple(at.session_state["single_fix_range"]) == (10, 17)
    assert at.session_state["single_compare_screen_id"] == "Paragraph"
    assert tuple(at.session_state["single_compare_fix_range"]) == (14, 21)


def test_a_demo_link_naming_a_screen_opens_that_screen_as_written():
    at = _open(
        source="demo",
        participant=READER,
        trial_id=TRIAL,
        screen="Questions",
        fix_range="100,105",
    )
    assert at.session_state["single_screen_id"] == "Questions"
    assert tuple(at.session_state["single_fix_range"]) == (100, 105)


def _draw_list(tmp_path, text: str):
    path = tmp_path / "VC_1.vcl"
    path.write_text(text)
    return read_draw_list(path)


def test_a_draw_list_reads_each_screen_and_its_images(tmp_path):
    screens = _draw_list(
        tmp_path,
        "0 CLEAR 255 255 255\n"
        "0 IMGLOAD TOP_LEFT  ../../runtime/images/title.png 368 186 1824 228\n"
        "-1552 CLEAR 255 255 255\n"
        "-1552 IMGLOAD TOP_LEFT ..\\..\\runtime\\images\\target.png 368 186\n"
        "-25822 CLEAR 0 0 0\n",
    )
    assert [(s.onset_ms, s.background) for s in screens] == [
        (0, (255, 255, 255)),
        (1552, (255, 255, 255)),
        (25822, (0, 0, 0)),
    ]
    assert screens[0].images == [DrawnImage("title.png", 368, 186, (1824, 228))]
    assert screens[1].images == [DrawnImage("target.png", 368, 186, None)]
    assert screens[2].images == []


def test_a_draw_command_it_cannot_draw_stops_the_build(tmp_path):
    with pytest.raises(ValueError, match="unsupported draw command"):
        _draw_list(tmp_path, "0 CLEAR 255 255 255\n0 DRAW_TEXT 10 10 hello\n")


def _screens(*onsets: int) -> list[DrawnScreen]:
    return [DrawnScreen(onset, (255, 255, 255)) for onset in onsets]


def test_each_part_lands_on_the_screen_shown_when_its_period_began():
    # The draw list counts from its first screen; the report in tracker time.
    screens = _screens(0, 1552, 2919, 4254, 5022)
    start = 1_391_690
    onsets = {
        "Title": start + 2,
        "Question_Preview": start + 2917,
        "Paragraph": start + 5019,
    }
    matched = match_screens(onsets, screens, reading="r")
    assert {part: s.onset_ms for part, s in matched.items()} == {
        "Title": 0,
        "Question_Preview": 2919,
        "Paragraph": 5022,
    }


def test_a_part_with_no_screen_at_its_onset_stops_the_build():
    screens = _screens(0, 2919)
    onsets = {"Title": 1000, "Paragraph": 1000 + 5022}
    with pytest.raises(ValueError, match="no screen of its own"):
        match_screens(onsets, screens, reading="r")


def test_a_screen_is_drawn_over_its_background_and_cut_to_its_images(tmp_path):
    ink = Image.new("RGBA", (4, 2), (0, 0, 0, 0))
    ink.putpixel((1, 0), (0, 0, 0, 255))
    ink.save(tmp_path / "word.png")
    Image.new("RGBA", (3, 3), (0, 0, 0, 255)).save(tmp_path / "hidden.png")
    screen = DrawnScreen(
        0,
        (255, 255, 255),
        [
            DrawnImage("word.png", 10, 20, (4, 2)),
            DrawnImage("word.png", 20, 25, None),
            DrawnImage("hidden.png", -1000, -1000, None),
        ],
    )
    image, x, y = compose_screen(screen, tmp_path)
    assert (x, y, image.size) == (10, 20, (14, 7))
    # Transparent pixels show the background; the ink stays where it was drawn.
    assert image.getpixel((0, 0)) == (255, 255, 255)
    assert image.getpixel((1, 0)) == (0, 0, 0)
    assert image.getpixel((11, 5)) == (0, 0, 0)


def test_an_image_drawn_at_another_size_stops_the_build(tmp_path):
    Image.new("RGBA", (4, 2)).save(tmp_path / "word.png")
    screen = DrawnScreen(0, (255, 255, 255), [DrawnImage("word.png", 0, 0, (8, 4))])
    with pytest.raises(ValueError, match="draws it at 8x4"):
        compose_screen(screen, tmp_path)


def test_the_demo_declares_onestops_font_on_every_screen():
    """The experiment drew every screen in Lucida Sans Typewriter, 19 px per letter."""
    from scanpath_studio import api
    from scanpath_studio.shared.constants import ONESTOP_FONT_FAMILY, ONESTOP_FONT_PX

    words = api.load_sample_data(names="canonical").words
    assert (words["stimulus_font_family"] == ONESTOP_FONT_FAMILY).all()
    assert words["stimulus_font_px"].eq(ONESTOP_FONT_PX).all()
    assert ONESTOP_FONT_PX * 1234 / 2048 == pytest.approx(19.0)


def test_the_demos_lines_stand_where_the_experiments_images_show_them():
    """A line's letters end at its baseline, so its image loses the most ink from
    one pixel row to the next exactly there."""
    import numpy as np
    from PIL import Image

    from scanpath_studio import api

    words = api.load_sample_data(names="canonical").words
    lines = words.groupby(["image_path", "image_x", "image_y", "stimulus_baseline_px"])
    assert len(lines) > words["image_path"].nunique()
    for (path, image_x, image_y, baseline), line in lines:
        with Image.open(path) as image:
            ink = 255 - np.asarray(image.convert("RGB")).min(axis=2).astype(int)
        left = max(int(line["x"].min() - image_x), 0)
        right = int((line["x"] + line["width"]).max() - image_x)
        # The 12 pixel rows on either side of the baseline.
        middle = int(baseline - image_y)
        rows = ink[middle - 12 : middle + 12, left:right].sum(axis=1)
        assert np.argmin(np.diff(rows, append=0)) == 11, (path, baseline)


def test_the_demos_words_stand_where_the_experiments_images_show_them():
    """The font draws a letter the same way everywhere, so its ink starts the same
    distance into its 19 px cell in every word: the words' declared middles put
    each first letter, and each last one, where the images have it."""
    import numpy as np
    from PIL import Image

    from scanpath_studio import api

    words = api.load_sample_data(names="canonical").words
    columns = ["image_path", "x", "y", "width", "height", "text"]
    words = words.drop_duplicates(columns)
    starts, ends = {}, {}
    for (path, image_x, image_y), screen in words.groupby(
        ["image_path", "image_x", "image_y"]
    ):
        with Image.open(path) as image:
            ink = 255 - np.asarray(image.convert("RGB")).min(axis=2).astype(int)
        for word in screen.itertuples():
            text = str(word.text)
            half = 19 * len(text) / 2
            top = max(int(word.y - image_y), 0)
            rows = slice(top, int(word.y + word.height - image_y))
            # From a pixel left of the letters' cells to one right of them.
            left = int(word.stimulus_center_px - half - image_x) - 1
            letters = ink[rows, max(left, 0) : left + 19 * len(text) + 2]
            inked = np.flatnonzero(letters.any(axis=0)) + max(left, 0) - left - 1
            bold = word.stimulus_font_weight
            starts.setdefault((text[0], bold), set()).add(int(inked[0]))
            ends.setdefault((text[-1], bold), set()).add(
                int(inked[-1]) - 19 * len(text)
            )
    assert len(starts) > 40
    assert {key: seen for key, seen in starts.items() if len(seen) > 1} == {}
    assert {key: seen for key, seen in ends.items() if len(seen) > 1} == {}


@pytest.mark.parametrize(
    ("part", "word", "left", "right", "start"),
    [
        ("Questions", "to", 814, 871, 824),  # an odd space: 10 px, then 9
        ("Title", "Wolf", 738, 834, 748),  # an even one: 10 px on both sides
        ("Answers", "Zero", 217, 333, 237),  # a one-word answer: 20 px
        ("Paragraph", "e-", 2144, 2198, 2154),  # cut short at a line's last hyphen
        ("Paragraph", "accelerate,", 1707, 1945, 1717),  # before a double space
        ("Paragraph", "all", 1945, 2030, 1964),  # after a double space
        (None, "all", 1945, 2030, 1964),  # a report of paragraphs alone
    ],
)
def test_onestops_words_start_where_the_experiment_started_them(
    part, word, left, right, start
):
    import pandas as pd

    from scanpath_studio.dataio.data import with_onestop_centers

    words = pd.DataFrame(
        {"IA_LABEL": [word], "IA_LEFT": [left], "IA_RIGHT": [right]}
        | ({"part": [part]} if part else {})
    )
    center = with_onestop_centers(words)["stimulus_center_px"].item()
    assert center - 19 * len(word) / 2 == start


def test_the_demos_title_screen_is_labelled_in_bold_as_its_image_is():
    """OneStop drew the article title in bold and every other screen in
    regular weight; the labels follow, on every surface that draws them."""
    from scanpath_studio import api

    data = api.load_sample_data(names="canonical")
    by_screen = data.words.groupby("screen_id")["stimulus_font_weight"].unique()
    assert by_screen.map(list).to_dict() == {
        "Answers": [400],
        "Feedback": [400],
        "Paragraph": [400],
        "QA": [400],
        "Question_Preview": [400],
        "Questions": [400],
        "Title": [700],
    }

    def label_weights(screen):
        fig = api.plot_scanpath(
            data.words, data.fixations, "l37_273", "l37_273_2_2_1_Adv", screen=screen
        )
        return set(next(t for t in fig.data if t.name == "words").textfont.weight)

    assert label_weights("Title") == {700}
    assert label_weights("Paragraph") == {400}


def test_the_render_command_labels_the_title_in_bold(tmp_path):
    from scanpath_studio import cli

    out = tmp_path / "title.html"
    cli.main(
        [
            "render",
            "--sample",
            "--participant",
            "l37_273",
            "--trial",
            "l37_273_2_2_1_Adv",
            "--screen",
            "Title",
            "-o",
            str(out),
        ]
    )
    assert '"weight":[700' in out.read_text(encoding="utf-8").replace(" ", "")


def test_plot_scanpath_draws_the_declared_font_unless_told_otherwise():
    from scanpath_studio import api

    data = api.load_sample_data(names="canonical")
    words, fixations = data.words, data.fixations
    trial = "l37_273_2_2_1_Adv"

    def label_font(**kw):
        fig = api.plot_scanpath(
            words, fixations, "l37_273", trial, screen="Feedback", **kw
        )
        return next(t for t in fig.data if t.name == "words").textfont.family

    assert "Lucida Sans Typewriter" in label_font()
    assert label_font(font_family="Georgia, serif") == "Georgia, serif"


def test_an_explicit_monospace_is_drawn_even_where_a_font_is_declared():
    from scanpath_studio import api

    data = api.load_sample_data(names="canonical")
    fig = api.plot_scanpath(
        data.words,
        data.fixations,
        "l37_273",
        "l37_273_2_2_1_Adv",
        screen="Feedback",
        font_family="monospace",
    )
    assert next(t for t in fig.data if t.name == "words").textfont.family == "monospace"


def test_share_code_names_a_font_that_differs_from_the_declared_one():
    """Picking plain Monospace on the demo must reach the snippet, or the
    recipe redraws in the demo's declared font."""
    from scanpath_studio.figures import code_snippet as cs
    from scanpath_studio.shared.constants import ONESTOP_FONT_FAMILY

    def names_font(font, declared):
        state = cs.ViewRequest(font_family=font, declared_font_family=declared)
        return "font_family" in dict(state.call_arguments(explicit=False))

    assert names_font("monospace", ONESTOP_FONT_FAMILY)
    assert not names_font(ONESTOP_FONT_FAMILY, ONESTOP_FONT_FAMILY)
    assert not names_font("monospace", None)


def test_a_font_named_by_the_caller_is_always_written():
    """`figure_code(font_family="monospace")` / `render --font-family monospace`
    name a choice, which the recipe must keep on a font-declaring dataset."""
    from scanpath_studio.figures import code_snippet as cs

    state = cs.ViewRequest(font_family="monospace", font_named=True)
    assert "font_family" in dict(state.call_arguments(explicit=False))
