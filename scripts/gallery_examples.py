"""Executable gallery examples shared by the visual index and detail pages."""

from __future__ import annotations

import html
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from textwrap import dedent

from docs_support import embed, saccade_class_legend

import scanpath_studio as sps
from scanpath_studio.figures.code_snippet import cite_comment
from scanpath_studio.figures.corpus_code import chart_parquet


@dataclass(frozen=True)
class Example:
    slug: str
    title: str
    caption: str
    build: Callable[[], dict]


def _scanpath() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.plot_scanpath(words, fixations, pid, tid, screen="Paragraph")
    return locals()


def _heatmap() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="Paragraph",
        show_heatmap=True,
        heatmap_style="Smoothed",
        show_fixations=False,
        show_saccades=False,
    )
    return locals()


def _text_lines() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.plot_scanpath(
        words, fixations, pid, tid, screen="Paragraph", color_by_line=True
    )
    return locals()


def _saccade_types() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="Paragraph",
        saccade_color_mode="By type",
        show_saccade_type_legend=False,
    )
    return locals()


def _illustration() -> dict:
    from scanpath_studio.dataio.synthetic import make_synthetic_words

    words = make_synthetic_words()
    fixations = words[["participant_id", "trial_id", "text_id", "word_id"]].copy()
    fixations["x"] = words["x"] + words["width"] / 2
    fixations["y"] = words["y"] + words["height"] / 2
    fixations["duration_ms"] = [100, 150, 120, 200, 90, 110]
    fixations["timestamp_ms"] = (
        fixations["duration_ms"].cumsum() - fixations["duration_ms"]
    )
    fixations["order_in_trial"] = range(1, len(fixations) + 1)
    fixations["pass_index"] = 1
    pid, tid = "synthetic", "synthetic_2line_demo"
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        canvas_size=(450, 340),
        fixation_snap_to_line=True,
        saccade_render_mode="Arc",
        illustration_text="Illustration · hand-drawn",
        show_fixation_index=True,
        show_duration_size_legend=False,
    )
    return locals()


def _hearts_arrows() -> dict:
    from scanpath_studio.dataio.synthetic import make_synthetic_words

    words = make_synthetic_words()
    fixations = words[["participant_id", "trial_id", "text_id", "word_id"]].copy()
    fixations["x"] = words["x"] + words["width"] / 2
    fixations["y"] = words["y"] + words["height"] / 2
    fixations["duration_ms"] = [100, 150, 120, 200, 90, 110]
    fixations["timestamp_ms"] = (
        fixations["duration_ms"].cumsum() - fixations["duration_ms"]
    )
    fixations["order_in_trial"] = range(1, len(fixations) + 1)
    fixations["pass_index"] = 1
    pid, tid = "synthetic", "synthetic_2line_demo"
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        canvas_size=(450, 300),
        fixation_symbol="heart",
        fixation_color="#d12d72",
        marker_size_range=(18, 30),
        fixation_opacity=0.85,
        fixation_snap_to_line=True,
        saccade_render_mode="Arc",
        show_saccade_arrows=True,
        saccade_color="#4f46a5",
        saccade_width=2.5,
        saccade_arrow_size=12,
        show_fixation_index=False,
        show_duration_size_legend=False,
        illustration_text="Illustration · hand-drawn",
    )
    return locals()


def _comparison() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_2_4_Ele"
    fig = sps.compare_scanpaths(
        words,
        fixations,
        (pid, tid),
        ("l7_183", "l7_183_2_2_4_Ele"),
        screen="Paragraph",
        screen_b="Paragraph",
        labels=("Participant A", "Participant B"),
        fit_to_monitor=False,
        crop_margin=50,
        show_legend=True,
        show_duration_size_legend=False,
        legend_layout={
            "compare": {
                "position": "top-center-outside",
                "arrangement": "side-by-side",
                "size": 24,
            }
        },
    )
    return locals()


def _raw_gaze() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_2_2_Adv"
    raw_gaze = sps.load_sample_raw_gaze()
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="Paragraph",
        raw_gaze=raw_gaze,
        fixation_opacity=0.35,
        show_saccades=False,
    )
    return locals()


def _replay() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.animate_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="Paragraph",
        fixation_index_range=(1, 40),
        playback_speed=2.0,
    )
    return locals()


def _word_boxes() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="Paragraph",
        show_heatmap=True,
        heatmap_style="Word boxes",
        show_fixations=False,
        show_saccades=False,
    )
    return locals()


def _highlighted_text() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="Paragraph",
        highlight_column="is_in_aspan",
        highlight_style="Mark text",
        show_saccades=False,
    )
    return locals()


def _redacted_text() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.plot_scanpath(
        words, fixations, pid, tid, screen="Paragraph", redact_text=True
    )
    return locals()


def _title_caption_legend() -> dict:
    words, fixations = sps.load_sample_data()
    pid, tid = "l37_273", "l37_273_2_1_1_Ele"
    fig = sps.plot_scanpath(
        words,
        fixations,
        pid,
        tid,
        screen="Paragraph",
        saccade_color_mode="By type",
        title="One participant, one article",
        title_font_size=34,
        caption="Marker size: fixation duration. Line color: saccade type.",
        caption_font_size=20,
        show_duration_size_legend=True,
        legend_layout={
            "saccades": {"position": "right-outside", "size": 18},
            "size_key": {"position": "bottom-right-outside", "size": 18},
        },
        fit_to_monitor=False,
        crop_margin=60,
    )
    return locals()


def _across_experiment() -> dict:
    from scanpath_studio.analysis.aggregation import metric_by_trial_index
    from scanpath_studio.dataio.data import derive_trial_index

    words, _ = sps.load_sample_data(names="canonical")
    reader = words[
        (words["participant_id"] == "l37_273") & (words["screen_id"] == "Paragraph")
    ].copy()
    reader["trial_index"] = derive_trial_index(reader)
    trend = metric_by_trial_index(reader, "total_fixation_duration_ms")
    fig = sps.plot_corpus_figure(
        trend,
        kind="trend",
        x_axis_title="Recorded trial order",
        measure_label="Mean total fixation duration per word (ms)",
        chart_title="Across the experiment · Participant A",
        canvas_width=1000,
        base_font_size=18,
        font_family="Arial",
        height=450,
    )
    return locals()


EXAMPLES = (
    Example("scanpath", "Scanpath", "Fixations and saccades over the text.", _scanpath),
    Example("heatmap", "Gaze heatmap", "Where fixation time concentrates.", _heatmap),
    Example(
        "word-boxes",
        "Word-box heatmap",
        "Fixation time within each word box.",
        _word_boxes,
    ),
    Example(
        "text-lines",
        "Fixations by line",
        "Fixations colored by their nearest text line.",
        _text_lines,
    ),
    Example(
        "saccade-types",
        "Saccade types",
        "Forward movements, skips, refixations, return sweeps and regressions.",
        _saccade_types,
    ),
    Example(
        "comparison",
        "Two participants",
        "Two complete readings of a shorter text, labeled Participant A and Participant B.",
        _comparison,
    ),
    Example(
        "raw-gaze",
        "Raw gaze",
        "EyeLink gaze samples recorded at 1,000 Hz under translucent fixation markers.",
        _raw_gaze,
    ),
    Example(
        "replay",
        "Replay",
        "The first forty fixations, played in reading order.",
        _replay,
    ),
    Example(
        "highlighted-text",
        "Highlighted text",
        "Mark a selected text span alongside its fixations.",
        _highlighted_text,
    ),
    Example(
        "redacted-text",
        "Redacted text",
        "A block over each word’s letters keeps the layout and hides the words.",
        _redacted_text,
    ),
    Example(
        "title-caption-legend",
        "Title, caption & legend",
        "A titled, captioned figure with its legends placed around the plot.",
        _title_caption_legend,
    ),
    Example(
        "across-experiment",
        "Across the experiment",
        "Mean reading time per word across one participant’s recorded trials.",
        _across_experiment,
    ),
    Example(
        "illustration",
        "Reading schematic",
        "A hand-drawn, two-line reading with snapped fixations and arced saccades.",
        _illustration,
    ),
    Example(
        "hearts-arrows",
        "Fully customizable",
        "Heart-shaped fixations and curved arrows, in a design of your own.",
        _hearts_arrows,
    ),
)
BY_SLUG = {example.slug: example for example in EXAMPLES}


@cache
def _build(slug: str) -> dict:
    return BY_SLUG[slug].build()


def gallery_cards() -> str:
    """Compact links with previews of the same example figures, including replay."""
    cards = []
    for example in EXAMPLES:
        figure = embed(_build(example.slug)["fig"], preview=True)
        cards.append(
            f'<a class="sps-gallery-card" href="{example.slug}/">'
            f'<div aria-hidden="true">{figure}</div>'
            f"<strong>{html.escape(example.title)}</strong>"
            f"<span>{html.escape(example.caption)}</span></a>"
        )
    return '<div class="sps-gallery-grid">' + "".join(cards) + "</div>"


_SCANPATH_PAGE = "assets/scanpath.html"


def _write_scanpath_page(site: Path) -> None:
    """Use the app's own plot and zoom toolbar in the guide and gallery."""
    from scanpath_studio.figures.plots import replay_page_box
    from scanpath_studio.ui.tabs import _true_scale_html, _true_scale_plot_html

    figure = _build("scanpath")["fig"]
    width, height, _ = replay_page_box(figure)
    markup, _ = _true_scale_html(
        '<script src="../javascripts/plotly.min.js"></script>'
        + _true_scale_plot_html(figure, key="example"),
        key="example",
        width=width,
        height=height,
        max_height=None,
        zoomable=True,
    )
    target = site / _SCANPATH_PAGE
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        '<!doctype html><meta charset="utf-8"><title>Scanpath example</title>' + markup,
        encoding="utf-8",
    )


def gallery_figure(slug: str) -> str:
    """The full interactive figure, including the replay player when needed."""
    if slug == "scanpath":
        # Both pages sit two directories below the site root. The app's
        # frame fits itself to the available width, including after a resize.
        return (
            f'<iframe src="../../{_SCANPATH_PAGE}" aria-label="Interactive scanpath" '
            'class="sps-figure" loading="lazy" allowfullscreen '
            'style="display:block;width:100%;border:0;aspect-ratio:16/9"></iframe>'
        )
    legend = saccade_class_legend() if slug == "saccade-types" else None
    return embed(_build(slug)["fig"], legend=legend)


def gallery_python(slug: str) -> str:
    """A standalone script using exactly the recipe that draws the figure."""
    source = inspect.getsource(BY_SLUG[slug].build)
    body = dedent("\n".join(source.splitlines()[1:-1])).strip()
    code = "import scanpath_studio as sps\n\n" + body
    code += f'\n\nsps.save_figure(fig, "{slug}.html")'
    return "```python\n" + code + "\n```"


def write_gallery_assets(site: Path) -> None:
    """The interactive scanpath and the gallery recipes' downloadable files."""
    _write_scanpath_page(site)
    for slug in ("illustration", "hearts-arrows"):
        target = site / "gallery" / slug
        target.mkdir(parents=True, exist_ok=True)
        example = _build(slug)
        example["words"].to_csv(target / "words.csv", index=False)
        example["fixations"].to_csv(target / "fixations.csv", index=False)
    target = site / "gallery" / "across-experiment"
    target.mkdir(parents=True, exist_ok=True)
    (target / "trend.parquet").write_bytes(
        chart_parquet(_build("across-experiment")["trend"])
    )
    code = (
        gallery_python("across-experiment")
        .removeprefix("```python\n")
        .removesuffix("\n```")
    )
    (target / "across-experiment.py").write_text(
        f"{cite_comment(python=True)}\n{code}\n", encoding="utf-8"
    )
