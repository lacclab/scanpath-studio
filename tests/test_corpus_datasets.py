"""Corpus Analysis' Groups compare datasets: *Compare with datasets*.

The pool the groups are drawn from can stack other datasets beside the open
one (`aggregation.combine_datasets`). These pin what the stack keeps apart
(each dataset's readers), what it keeps together (a text two datasets
share), which measures it offers, and that a table drawn from it replays
from its recipe through the API and the CLI as the app drew it.
"""

from __future__ import annotations

import functools
import hashlib
import json

import pandas as pd
import pytest

from scanpath_studio import api, cli
from scanpath_studio.analysis.aggregation import (
    DATASET_COLUMN,
    MEASURES,
    available_measures,
    combine_datasets,
    group_word_difference,
    narrow_dataset,
    resolve_group_spec,
)
from scanpath_studio.analysis.analysis_recipe import (
    analysis_choices,
    build_analysis_recipe,
    group_definition,
)
from scanpath_studio.ui.corpus_datasets import _filter_key
from tests import made_up_study
from tests.conftest import APP_SCRIPT, editor_key, pin_view

#: The made-up study's readers, split into two studies that read the same texts.
FIRST_READERS = ["p01", "p02", "p03"]


def _words(participants, **columns):
    n = len(participants)
    return pd.DataFrame(
        {
            "participant_id": participants,
            "trial_id": ["t1"] * n,
            "text_id": ["story"] * n,
            "word_id": list(range(1, n + 1)),
            "total_fixation_duration_ms": [200.0] * n,
            **columns,
        }
    )


def _fixations(participants):
    n = len(participants)
    return pd.DataFrame(
        {
            "participant_id": participants,
            "trial_id": ["t1"] * n,
            "x": [10.0] * n,
            "y": [20.0] * n,
            "duration_ms": [180.0] * n,
        }
    )


def _two_studies():
    """The made-up study as two datasets of three readers each."""
    words, fixations = made_up_study.load(names="canonical")
    first_words = words["participant_id"].isin(FIRST_READERS)
    first_fix = fixations["participant_id"].isin(FIRST_READERS)
    return (
        (words[first_words], fixations[first_fix]),
        (words[~first_words], fixations[~first_fix]),
    )


class TestCombineDatasets:
    def test_each_row_names_its_dataset_and_other_readers_are_qualified(self):
        words, fixations = combine_datasets(
            {
                "Lab": (_words(["p1", "p2"]), _fixations(["p1"])),
                "Other lab": (_words(["p1"]), _fixations(["p1"])),
            }
        )
        assert words[DATASET_COLUMN].tolist() == ["Lab", "Lab", "Other lab"]
        assert words["participant_id"].tolist() == ["p1", "p2", "Other lab · p1"]
        assert fixations["participant_id"].tolist() == ["p1", "Other lab · p1"]
        # The same ID in two studies is two readers.
        assert words["participant_id"].nunique() == 3

    def test_a_shared_text_stays_one_text(self):
        words, _ = combine_datasets(
            {
                "A": (_words(["p1"], unique_text_id=["story_v1"]), None),
                "B": (_words(["q1"]), None),
            }
        )
        # B has no `unique_text_id`; it takes its own text ID there rather
        # than dropping out of every text view, which reads that column first.
        assert words["unique_text_id"].tolist() == ["story_v1", "story"]
        assert words["text_id"].tolist() == ["story", "story"]

    def test_only_measures_every_dataset_carries_are_offered(self):
        words, fixations = combine_datasets(
            {
                "A": (
                    _words(["p1"], first_fixation_duration_ms=[150.0]),
                    _fixations(["p1"]),
                ),
                "B": (_words(["q1"]), pd.DataFrame()),
            }
        )
        offered = {m.key for m in available_measures(words, fixations)}
        assert "tfd" in offered
        assert "ffd" not in offered  # B's Words table has no first fixation
        assert "fix_dur" not in offered  # B has no fixations at all
        assert len(fixations) == 1

    @pytest.mark.parametrize("names", [(), ("A", " "), (1, "1")])
    def test_names_must_be_given_and_distinct(self, names):
        tables = (_words(["p1"]), None)
        with pytest.raises(ValueError, match="dataset"):
            combine_datasets(dict.fromkeys(names, tables))

    def test_the_api_takes_each_datasets_own_column_names(self):
        sample = made_up_study.load()  # the study's own names
        words, fixations = api.combine_datasets(
            {"Study": sample, "Again": made_up_study.load()}
        )
        assert set(words[DATASET_COLUMN]) == {"Study", "Again"}
        assert len(words) == 2 * len(sample.words)
        assert len(fixations) == 2 * len(sample.fixations)
        assert "total_fixation_duration_ms" in words


class TestNarrowDataset:
    """An added dataset's own filters keep whole readings of it."""

    def test_readers_values_and_ranges_keep_whole_readings(self):
        words, fixations = made_up_study.load(names="canonical")
        cases = [
            ({"participants": ["p01", "p02"]}, {"p01", "p02"}),
            ({"conditions": {"reader_group": ["L2"]}}, None),
            ({"ranges": {"trial_index": [1, 2]}}, None),
        ]
        for selection, readers in cases:
            kept_words, kept_fix = narrow_dataset(words, fixations, selection)
            assert 0 < len(kept_words) < len(words), selection
            readings = set(zip(kept_fix.participant_id, kept_fix.trial_id))
            # Every kept reading keeps all its rows in both tables.
            assert len(kept_fix) == sum(
                (p, t) in readings
                for p, t in zip(fixations.participant_id, fixations.trial_id)
            )
            assert set(zip(kept_words.participant_id, kept_words.trial_id)) == readings
            assert len(kept_words) == sum(
                (p, t) in readings for p, t in zip(words.participant_id, words.trial_id)
            )
            if readers is not None:
                assert set(kept_words.participant_id) == readers
        kept_words, _ = narrow_dataset(
            words, fixations, {"conditions": {"reader_group": ["L2"]}}
        )
        assert set(kept_words["reader_group"]) == {"L2"}

    def test_none_keeps_everything(self):
        words, fixations = made_up_study.load(names="canonical")
        assert narrow_dataset(words, fixations, {}) == (words, fixations)
        assert narrow_dataset(words, None, None)[1] is None

    @pytest.mark.parametrize(
        ("selection", "message"),
        [
            ({"metadata": {}}, "Unsupported dataset filter: metadata"),
            ({"conditions": {"genre": ["x"]}}, "no field genre"),
        ],
    )
    def test_an_unknown_filter_is_refused(self, selection, message):
        words, fixations = made_up_study.load(names="canonical")
        with pytest.raises(ValueError, match=message):
            narrow_dataset(words, fixations, selection)


def _difference_recipe(words, fixations, table):
    """The recipe the app writes for a difference profile of two datasets."""
    csv = table.to_csv(index=False, lineterminator="\n").encode()
    return build_analysis_recipe(
        app_version="test",
        dataset={"name": "Study A", "source": "Study A"},
        trial_filters=[],
        pool={},
        analysis=analysis_choices(
            section="Groups",
            view="Difference word profile",
            text=("text_id", "bees"),
            screen="passage",
            measure=MEASURES["tfd"],
            aggregation="mean",
            min_readers=1,
            groups=[
                group_definition(name, {DATASET_COLUMN: [name]})
                for name in ("Study A", "Study B")
            ],
        ),
        table_file="difference.csv",
        counts={"rows": len(table), "sha256": hashlib.sha256(csv).hexdigest()},
        selection={},
        inputs={},
        compared_datasets=[{"name": "Study B", "source": "Study B"}],
    )


def test_a_recipe_of_two_datasets_replays_with_the_other_datasets_tables():
    first, second = _two_studies()
    words, fixations = combine_datasets({"Study A": first, "Study B": second})
    specs = [
        resolve_group_spec({DATASET_COLUMN: [name]}, words, fixations).spec
        for name in ("Study A", "Study B")
    ]
    table = group_word_difference(
        words,
        "text_id",
        "bees",
        MEASURES["tfd"],
        spec_a=specs[0],
        spec_b=specs[1],
        screen_id="passage",
    )
    # Both studies read the text, so every word compares three readers each.
    assert table["n_a"].eq(3).all() and table["n_b"].eq(3).all()
    recipe = _difference_recipe(words, fixations, table)
    assert recipe["compared_datasets"] == [{"name": "Study B", "source": "Study B"}]

    replayed = api.run_analysis_recipe(
        recipe, *first, compared_datasets={"Study B": second}
    )
    pd.testing.assert_frame_equal(replayed, table.reset_index(drop=True))

    with pytest.raises(ValueError, match="missing: \\['Study B'\\]"):
        api.run_analysis_recipe(recipe, *first)
    with pytest.raises(ValueError, match="missing"):
        api.run_analysis_recipe(
            recipe, *first, compared_datasets={"Study B": second, "C": second}
        )


def test_a_filtered_compared_dataset_replays_from_its_whole_tables():
    first, second = _two_studies()
    selection = {"conditions": {"condition": ["Reading"]}}
    words, fixations = combine_datasets(
        {"Study A": first, "Study B": narrow_dataset(*second, selection)}
    )
    specs = [
        resolve_group_spec({DATASET_COLUMN: [name]}, words, fixations).spec
        for name in ("Study A", "Study B")
    ]
    table = group_word_difference(
        words,
        "text_id",
        "bees",
        MEASURES["tfd"],
        spec_a=specs[0],
        spec_b=specs[1],
        screen_id="passage",
    )
    # Only p04 and p06 read bees for comprehension.
    assert table["n_b"].eq(2).all()
    recipe = _difference_recipe(words, fixations, table)
    recipe["compared_datasets"][0]["selection"] = selection
    replayed = api.run_analysis_recipe(
        recipe, *first, compared_datasets={"Study B": second}
    )
    pd.testing.assert_frame_equal(replayed, table.reset_index(drop=True))

    recipe["compared_datasets"][0]["selection"] = {"metadata": {}}
    with pytest.raises(ValueError, match="Unsupported compared-dataset filter"):
        api.run_analysis_recipe(recipe, *first, compared_datasets={"Study B": second})


def test_a_compared_dataset_without_the_recipes_measure_is_refused():
    first, second = _two_studies()
    recipe = _difference_recipe(*first, pd.DataFrame())
    lacking = (second[0].drop(columns="total_fixation_duration_ms"), second[1])
    with pytest.raises(ValueError, match="lacks the recipe's reading measure 'tfd'"):
        api.run_analysis_recipe(recipe, *first, compared_datasets={"Study B": lacking})


def test_a_single_dataset_recipe_refuses_compared_tables():
    first, second = _two_studies()
    recipe = _difference_recipe(*first, pd.DataFrame())
    del recipe["compared_datasets"]
    with pytest.raises(ValueError, match="compares no other dataset"):
        api.run_analysis_recipe(recipe, *first, compared_datasets={"B": second})


@pytest.mark.parametrize(
    ("flags", "message"),
    [
        (["--compare-fixations", "f.csv"], "needs --compare-words"),
        (["--compare-words", "w.csv"], "compares no other dataset"),
    ],
)
def test_the_cli_refuses_a_partial_compared_dataset(tmp_path, flags, message):
    recipe = tmp_path / "r.json"
    recipe.write_text("{}", encoding="utf-8")
    args = cli._recipe_parser().parse_args(
        [str(recipe), "--sample", "-o", str(tmp_path / "o.csv"), *flags]
    )
    with pytest.raises(SystemExit, match=message):
        cli._recipe_compared_dataset({}, args)


streamlit_testing = pytest.importorskip("streamlit.testing.v1")

TWO_GROUP_VIEWS = (
    "Group means",
    "Overlaid distributions",
    "Difference word profile",
    "Overlaid word profiles",
    "Side-by-side summary bars",
    "Within-participant contrast",
    "Two-group word heatmap",
)


def _groups_page():
    at = streamlit_testing.AppTest.from_file(APP_SCRIPT, default_timeout=180)
    made_up_study.open_in(at, select=False)
    at.run()
    pin_view(at, "Corpus Analysis")
    at.session_state["ui_mode"] = "full"
    at.session_state["corpus_subtab"] = "Groups"
    at.run()
    assert not at.exception, at.exception
    return at


def _compare_with(at, datasets):
    picker = at.multiselect(key=editor_key(at, "corpus_compared_datasets"))
    picker.set_value(datasets).run()
    assert not at.exception, at.exception


def _filter(at, field, values):
    """Set one of the added made-up study's filters."""
    picker = at.multiselect(key=editor_key(at, _filter_key(made_up_study.NAME, field)))
    picker.set_value(values).run()
    assert not at.exception, at.exception


@pytest.mark.timeout(300)
def test_adding_a_dataset_splits_the_groups_by_dataset():
    at = _groups_page()
    picker = at.multiselect(key=editor_key(at, "corpus_compared_datasets"))
    assert made_up_study.NAME in picker.options
    assert "Sample data" not in picker.options  # the open dataset
    _compare_with(at, [made_up_study.NAME])
    state = at.session_state
    assert state["cmp_field"] == DATASET_COLUMN
    assert (state["cmp_a"], state["cmp_b"]) == (["Sample data"], [made_up_study.NAME])
    captions = " ".join(c.value for c in at.caption)
    assert "**Group A (Sample data)**: 4 participants" in captions
    assert "**Group B (Made-up study)**: 6 participants" in captions
    assert "no participant in both" in captions
    for view in TWO_GROUP_VIEWS:
        state["cmp_view"] = view
        at.run()
        assert not at.exception, (view, at.exception)
    # The two datasets share no text, which a word view says: its text is the
    # most read one, the made-up study's.
    state["cmp_view"] = "Difference word profile"
    at.run()
    assert any(
        "No readings of this text in **Sample data**" in i.value for i in at.info
    )

    # The added dataset's own filters narrow its group.
    _filter(at, "reader_group", ["L1"])
    captions = " ".join(c.value for c in at.caption)
    assert "**Group B (Made-up study)**: 3 participants" in captions
    assert "**Made-up study**: 12 of 24 readings kept by its filters" in captions
    _filter(at, "reader_group", [])

    state["groups_compare"] = False
    at.run()
    assert not at.exception, at.exception
    assert any("Made-up study · 6 participants" in c.value for c in at.caption)

    state["groups_compare"] = True
    at.run()
    _filter(at, "participants", ["p01"])
    _compare_with(at, [])
    assert at.session_state["cmp_field"] != DATASET_COLUMN
    assert not any(made_up_study.NAME in c.value for c in at.caption)
    # Its filters went with it: added again, it starts whole.
    assert _filter_key(made_up_study.NAME, "participants") not in at.session_state


@pytest.mark.timeout(300)
def test_a_two_dataset_table_replays_through_the_api_and_the_cli(monkeypatch, tmp_path):
    """The app's two downloads are the oracle: the recipe and the table."""
    from scanpath_studio.ui import corpus_tab

    captured = {}

    def capture(func, *args, **kwargs):
        callback = functools.partial(func, *args, **kwargs)
        if func is corpus_tab._recipe_json and args[2].startswith("difference_"):
            captured["recipe"] = callback
        elif func is corpus_tab._tidy_csv and "diff" in args[0]:
            captured["csv"] = callback
        return callback

    monkeypatch.setattr(corpus_tab, "partial", capture)
    at = _groups_page()
    _compare_with(at, [made_up_study.NAME])
    _filter(at, "condition", ["Reading"])
    at.session_state["cmp_view"] = "Difference word profile"
    at.run()
    assert not at.exception, at.exception
    expected = captured["csv"]()
    saved = tmp_path / "difference.recipe.json"
    saved.write_text(captured["recipe"](), encoding="utf-8")
    recipe = json.loads(saved.read_bytes())
    assert recipe["dataset"]["name"] == "Sample data"
    (compared,) = recipe["compared_datasets"]
    assert (compared["name"], compared["source"]) == (
        made_up_study.NAME,
        made_up_study.NAME,
    )
    assert compared["selection"] == {"conditions": {"condition": ["Reading"]}}
    assert recipe["analysis"]["groups"][1]["constraints"] == [
        {"field": DATASET_COLUMN, "values": [made_up_study.NAME]}
    ]

    table = api.run_analysis_recipe(
        saved,
        *api.load_sample_data(),
        compared_datasets={made_up_study.NAME: made_up_study.load()},
    )
    assert table.to_csv(index=False, lineterminator="\n").encode() == expected
    out = tmp_path / "difference.csv"
    cli.main(
        [
            "recipe",
            str(saved),
            "--sample",
            *made_up_study.flags(prefix="compare-"),
            "-o",
            str(out),
        ]
    )
    assert out.read_bytes() == expected
    with pytest.raises(SystemExit, match="Study B|Made-up study"):
        cli.main(["recipe", str(saved), "--sample", "-o", str(out)])
