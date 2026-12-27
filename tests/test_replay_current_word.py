"""The moving outline follows assignments on the visible screen's clock."""

import pytest

from scanpath_studio import api
from scanpath_studio.dataio import synthetic
from scanpath_studio.figures import plots, replay_frames


def _compact(words, fixations, **options):
    fig, _ = plots.build_scanpath_replay(
        words,
        fixations,
        compact=True,
        canvas_width=800,
        canvas_height=600,
        base_font_size=16,
        highlight_current_word=True,
        **options,
    )
    return fig


def _position(fig, ms, reader=0):
    runs = fig.layout.meta[replay_frames.READINGS]
    frame = replay_frames.at_time(fig.frames[0].to_plotly_json(), runs, ms, "probe")
    box = frame["data"][runs[reader]["word_slot"]]
    return box["x"][0], box["y"][0]


def test_gap_before_a_refixation_and_off_text_fixation():
    w, f = synthetic.load_synthetic_data()
    f.loc[f.index[0], "duration_ms"] = 77
    fig = _compact(w, f)
    assert _position(fig, 76.99) == (100, 100)
    assert _position(fig, 77) == _position(fig, 99) == (None, None)
    assert _position(fig, 100) == (100, 100)
    assert _position(fig, 150) == (200, 100)
    assert _position(fig, 790) == _position(fig, 960) == (None, None)
    assert next(t for t in fig.data if t.name == "Scanpath A").x[0] == 115


def test_mapped_assignment_beats_coordinates_even_for_blanks_and_repeated_labels():
    w, f = synthetic.load_synthetic_data()
    w.loc[w.word_id == 4, "text"] = "The"
    fig = _compact(w, f.iloc[:3].assign(word_id=[4, None, 999]))
    assert _position(fig, 0) == (200, 200)
    assert _position(fig, 100) == _position(fig, 150) == (None, None)
    assert not replay_frames.word_regions(w.assign(word_id=4))


def test_each_reader_uses_its_own_match_to_the_displayed_page():
    w, f = synthetic.load_synthetic_data()
    other = w.copy()
    other.loc[other.word_id == 1, "text"] = "different"
    fig = _compact(w, f, words_b=other, fixations_b=f.iloc[2:].copy())
    assert _position(fig, 0) == (100, 100)
    assert _position(fig, 0, 1) == (None, None)
    assert _position(fig, 150, 1) == (300, 100)


@pytest.mark.parametrize(
    "options", [{"show_word_labels": False}, {"redact_text": True}]
)
def test_hidden_text_suppresses_the_outline(options):
    w, f = synthetic.load_synthetic_data()
    fig = _compact(w, f, **options)
    run = fig.layout.meta[replay_frames.READINGS][0]
    assert "word_slot" not in run and "word_boxes" not in run
    assert all(t.name != "Current word" for t in fig.data)
    if options.get("redact_text"):
        assert not any(run["words"])


def test_api_can_replay_words_alone():
    w, f = synthetic.load_synthetic_data()
    fig = api.animate_scanpath(
        w,
        f,
        synthetic.PARTICIPANT,
        synthetic.TRIAL,
        highlight_current_word=True,
        show_fixations=False,
        show_saccades=False,
    )
    assert len(fig.frames) > 1
    run = fig.layout.meta[replay_frames.READINGS][0]
    assert not run["points"] and run["saccades"] is None
    assert fig.frames[0].data[run["word_slot"]].x[0] == 100
    assert fig.frames[-1].data[run["word_slot"]].x[0] is None


@pytest.mark.parametrize(
    "missing", ["page", "assignment", "duration", "empty clock", "superseded"]
)
def test_words_only_requires_at_least_one_interval(missing):
    w, f = synthetic.load_synthetic_data()
    if missing == "page":
        w = None
    elif missing == "assignment":
        f = f.assign(word_id=999)
    elif missing == "empty clock":
        f = f.iloc[:1].assign(duration_ms=0)
    elif missing == "superseded":
        f = f.iloc[:2].assign(
            word_id=[1, None], timestamp_ms=[0, 0], duration_ms=[200, 300]
        )
    else:
        f = f.assign(duration_ms=float("nan"))
    with pytest.raises(replay_frames.NoWordPlaybackError, match="Turn on Fixations"):
        api.animate_scanpath(
            w,
            f,
            synthetic.PARTICIPANT,
            synthetic.TRIAL,
            highlight_current_word=True,
            show_fixations=False,
            show_saccades=False,
        )


def test_word_only_legend_and_a_missing_comparison_stimulus():
    w, f = synthetic.load_synthetic_data()
    fig = _compact(
        w,
        f,
        words_b=w,
        fixations_b=f,
        show_fixations=False,
        show_saccades=False,
        show_legend=True,
    )
    assert len({t.name for t in fig.data if t.showlegend}) == 2
    other = _compact(w, f, words_b=w.iloc[:0], fixations_b=f.assign(word_id=0))
    b = other.layout.meta[replay_frames.READINGS][1]
    assert "word_slot" not in b and not any(b["words"])
