"""One join for a stimulus-level Words table, whatever the trial ids.

A Words table with no Participant ID holds one set of word boxes per *text*,
shared by every reading of it. Each reading — ``(participant_id, trial_id[,
screen_id])`` of the fixations — takes the boxes of its text through the key it
shares with the Words table: its own trial id when the Words table is keyed by the
readings' ids, else its Text ID (trial ids that embed the reader, a repeated
reading's ``_r2``). When neither reaches one reading the load refuses rather
than add a dataset with no AOIs.
"""

from __future__ import annotations

import pandas as pd
import pytest

import scanpath_studio as sps
from scanpath_studio import data as data_module
from scanpath_studio.data import StimulusJoin, StimulusJoinError, normalize
from scanpath_studio.data_fields import TableKind
from scanpath_studio.readings import extract_trial


def plan_stimulus_join(
    words: pd.DataFrame, fixations: pd.DataFrame
) -> StimulusJoin | None:
    """The join `broadcast_stimulus_words` makes for ``words``, or ``None`` when
    there is nothing to join: the words carry a Participant ID (so they are not
    stimulus-level), or either frame is empty."""
    if (
        data_module.STIMULUS_WORDS_FLAG not in words.columns
        or words.empty
        or fixations.empty
    ):
        return None
    return data_module._plan_stimulus_join(words, fixations)[0]


def _text_words() -> pd.DataFrame:
    """A text-level Words table keyed by ``unique_paragraph_id``: no reader, no
    per-reader trial id."""
    return pd.DataFrame(
        {
            "unique_paragraph_id": ["1_1_Ele"] * 2 + ["1_2_Adv"],
            "IA_ID": [1, 2, 1],
            "IA_LABEL": ["Hello", "world", "Bye"],
            "IA_LEFT": [100, 200, 100],
            "IA_RIGHT": [180, 280, 160],
            "IA_TOP": [50, 50, 50],
            "IA_BOTTOM": [100, 100, 100],
        }
    )


def _reader_fixations() -> pd.DataFrame:
    """Fixations whose trial id embeds the reader (`l37_1129_1_1_Ele`)."""
    rows = []
    for reader in ("l37", "l42"):
        for text in ("1_1_Ele", "1_2_Adv"):
            for x in (140.0, 240.0):
                rows.append(
                    {
                        "participant_id": reader,
                        "unique_trial_id": f"{reader}_1129_{text}",
                        "unique_paragraph_id": text,
                        "CURRENT_FIX_X": x,
                        "CURRENT_FIX_Y": 75.0,
                        "CURRENT_FIX_DURATION": 200,
                    }
                )
    return pd.DataFrame(rows)


class TestReaderEmbeddedTrialIds:
    def test_every_reading_gets_the_boxes_of_its_text(self):
        words, fixations = sps.load_scanpath_data(
            words=_text_words(), fixations=_reader_fixations(), names="canonical"
        )
        assert len(set(zip(fixations["participant_id"], fixations["trial_id"]))) == 4
        for reader in ("l37", "l42"):
            ele = extract_trial(words, reader, f"{reader}_1129_1_1_Ele")
            adv = extract_trial(words, reader, f"{reader}_1129_1_2_Adv")
            assert ele["text"].tolist() == ["Hello", "world"]
            assert adv["text"].tolist() == ["Bye"]
        # The boxes carry the reading's own ids, the Words table's text id.
        assert set(words["trial_id"]) == set(fixations["trial_id"])
        assert set(words["text_id"]) == {"1_1_Ele", "1_2_Adv"}
        assert data_module.STIMULUS_WORDS_FLAG not in words.columns

    def test_the_plan_names_the_text_id(self):
        words = normalize(
            TableKind.WORDS,
            _text_words(),
            data_module.propose_word_schema(_text_words()),
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS,
            _reader_fixations(),
            data_module.propose_fix_schema(_reader_fixations()),
        ).frame
        join = plan_stimulus_join(words, fixations)
        assert join is not None
        assert (join.key, join.readings, join.matched) == ("text_id", 4, 4)
        assert join.describe().startswith("Words attach to trials by Text ID")

    def test_a_mapped_text_column_of_any_name_joins(self):
        """Nothing about `unique_paragraph_id` is special: a Text ID mapped to
        an arbitrary column in both tables is the same join."""
        words_raw = pd.DataFrame(
            {
                "item": ["a", "a", "b"],
                "wid": [0, 1, 0],
                "L": [0.0, 50.0, 0.0],
                "R": [40.0, 90.0, 60.0],
                "T": [0.0, 0.0, 0.0],
                "B": [20.0, 20.0, 20.0],
            }
        )
        fix_raw = pd.DataFrame(
            {
                "subj": ["p1", "p1", "p2"],
                "trial": ["p1-a", "p1-b", "p2-a"],
                "item": ["a", "b", "a"],
                "fx": [10.0, 10.0, 60.0],
                "fy": [5.0, 5.0, 5.0],
                "dur": [100, 120, 90],
            }
        )
        words, _ = sps.load_scanpath_data(
            words=words_raw,
            fixations=fix_raw,
            word_schema={
                "trial": "item",
                "text_id": "item",
                "word_id": "wid",
                "left": "L",
                "right": "R",
                "top": "T",
                "bottom": "B",
            },
            fix_schema={
                "participant": "subj",
                "trial": "trial",
                "text_id": "item",
                "x": "fx",
                "y": "fy",
                "duration": "dur",
            },
            names="canonical",
        )
        assert len(extract_trial(words, "p1", "p1-a")) == 2
        assert len(extract_trial(words, "p1", "p1-b")) == 1
        assert len(extract_trial(words, "p2", "p2-a")) == 2


class TestSharedAndRepeatedIds:
    def _words(self) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "text_id": ["t1", "t1", "t2"],
                "word_id": [1, 2, 1],
                "word": ["Hello", "world", "Bye"],
                "left": [100, 200, 100],
                "right": [180, 280, 160],
                "top": [50, 50, 50],
                "bottom": [100, 100, 100],
            }
        )

    def test_ids_shared_across_readers_join_by_trial_id(self):
        fixations = pd.DataFrame(
            {
                "reader_id": [7, 7, 8],
                "text_id": ["t1", "t2", "t1"],
                "x": [140.0, 130.0, 240.0],
                "y": [75.0] * 3,
                "fixation_duration": [180, 220, 150],
            }
        )
        words_norm = normalize(
            TableKind.WORDS,
            self._words(),
            data_module.propose_word_schema(self._words()),
        ).frame
        fix_norm = normalize(
            TableKind.FIXATIONS, fixations, data_module.propose_fix_schema(fixations)
        ).frame
        join = plan_stimulus_join(words_norm, fix_norm)
        assert join.key == "trial_id"
        assert join.matched == join.readings == 3
        words, _ = sps.load_scanpath_data(
            words=self._words(), fixations=fixations, names="canonical"
        )
        for reader in ("7", "8"):
            assert extract_trial(words, reader, "t1")["text"].tolist() == [
                "Hello",
                "world",
            ]

    def test_a_repeated_reading_joins_by_the_id_it_was_recorded_under(self):
        """A repeated reading falls out of the general join: `_disambiguate_repeated_readings`
        records the id it suffixed (`_base_trial_id`), so the `_r2` reading finds
        its boxes by trial id, and its fallback Text ID is the unsuffixed id."""
        fixations = pd.DataFrame(
            {
                "reader_id": [7, 7, 7, 7],
                "paragraph": ["t1", "t1", "t1", "t1"],
                "TRIAL_INDEX": [1, 1, 3, 3],
                "fixation_duration": [180, 220, 150, 200],
                "x": [140.0, 240.0, 140.0, 240.0],
                "y": [75.0] * 4,
            }
        )
        fix_schema = {
            "participant": "reader_id",
            "trial": "paragraph",
            "x": "x",
            "y": "y",
            "duration": "fixation_duration",
        }
        fix_norm = normalize(TableKind.FIXATIONS, fixations, fix_schema).frame
        # No Text ID mapped: it falls back to the *unsuffixed* trial id.
        assert set(fix_norm["trial_id"]) == {"t1", "t1_r2"}
        assert set(fix_norm["text_id"]) == {"t1"}
        words_norm = normalize(
            TableKind.WORDS,
            self._words(),
            data_module.propose_word_schema(self._words()),
        ).frame
        assert set(fix_norm[data_module.BASE_TRIAL_ID]) == {"t1"}
        join = plan_stimulus_join(words_norm, fix_norm)
        assert (join.key, join.matched, join.readings) == ("trial_id", 2, 2)
        words, _ = sps.load_scanpath_data(
            words=self._words(),
            fixations=fixations,
            fix_schema=fix_schema,
            names="canonical",
        )
        for trial in ("t1", "t1_r2"):
            assert extract_trial(words, "7", trial)["text"].tolist() == [
                "Hello",
                "world",
            ]

    def test_per_reader_word_tables_are_not_broadcast(self):
        words = self._words().assign(reader_id=7)
        fixations = pd.DataFrame(
            {
                "reader_id": [7],
                "text_id": ["t1"],
                "x": [140.0],
                "y": [75.0],
                "fixation_duration": [180],
            }
        )
        w = normalize(
            TableKind.WORDS, words, data_module.propose_word_schema(words)
        ).frame
        f = normalize(
            TableKind.FIXATIONS, fixations, data_module.propose_fix_schema(fixations)
        ).frame
        assert plan_stimulus_join(w, f) is None


class TestNoJoinRefuses:
    def test_no_shared_trial_or_text_raises(self):
        fixations = _reader_fixations().assign(unique_paragraph_id="other")
        with pytest.raises(StimulusJoinError, match="Text ID"):
            sps.load_scanpath_data(
                words=_text_words(), fixations=fixations, names="canonical"
            )

    def test_the_error_is_a_value_error_for_api_callers(self):
        assert issubclass(StimulusJoinError, ValueError)

    def test_an_ambiguous_text_id_is_not_used(self):
        """An article-level Text ID over paragraph-level boxes names several
        of the Words table's trials; joining on it would hand a reading every
        paragraph of the article. The trial id is used instead when it joins,
        and the refusal says why when it does not."""
        words = pd.DataFrame(
            {
                "trial": ["art1_p1", "art1_p2"],
                "article": ["art1", "art1"],
                "wid": [0, 0],
                "L": [0.0, 0.0],
                "R": [40.0, 40.0],
                "T": [0.0, 0.0],
                "B": [20.0, 20.0],
            }
        )
        word_schema = {
            "trial": "trial",
            "text_id": "article",
            "word_id": "wid",
            "left": "L",
            "right": "R",
            "top": "T",
            "bottom": "B",
        }
        fix_schema = {
            "participant": "subj",
            "trial": "trial",
            "text_id": "article",
            "x": "fx",
            "y": "fy",
            "duration": "dur",
        }
        shared = pd.DataFrame(
            {
                "subj": ["p1", "p2"],
                "trial": ["art1_p1", "art1_p2"],
                "article": ["art1", "art1"],
                "fx": [10.0, 10.0],
                "fy": [5.0, 5.0],
                "dur": [100, 100],
            }
        )
        w, _ = sps.load_scanpath_data(
            words=words,
            fixations=shared,
            word_schema=word_schema,
            fix_schema=fix_schema,
            names="canonical",
        )
        assert len(extract_trial(w, "p1", "art1_p1")) == 1
        assert len(extract_trial(w, "p2", "art1_p2")) == 1
        per_reader = shared.assign(trial=["p1_art1_p1", "p2_art1_p2"])
        with pytest.raises(StimulusJoinError, match="'art1'"):
            sps.load_scanpath_data(
                words=words,
                fixations=per_reader,
                word_schema=word_schema,
                fix_schema=fix_schema,
                names="canonical",
            )

    def test_a_partial_join_keeps_the_readings_it_reaches(self):
        fixations = _reader_fixations()
        fixations.loc[fixations["participant_id"] == "l42", "unique_paragraph_id"] = (
            "unknown"
        )
        w = normalize(
            TableKind.WORDS,
            _text_words(),
            data_module.propose_word_schema(_text_words()),
        ).frame
        f = normalize(
            TableKind.FIXATIONS, fixations, data_module.propose_fix_schema(fixations)
        ).frame
        join = plan_stimulus_join(w, f)
        assert (join.key, join.readings, join.matched) == ("text_id", 4, 2)
        assert "2 of 4 trials" in join.describe()

    def test_the_cli_prints_the_refusal(self, tmp_path, capsys):
        from scanpath_studio import cli

        words_path = tmp_path / "words.csv"
        fix_path = tmp_path / "fix.csv"
        _text_words().to_csv(words_path, index=False)
        _reader_fixations().assign(unique_paragraph_id="other").to_csv(
            fix_path, index=False
        )
        with pytest.raises(SystemExit) as excinfo:
            cli.main(
                [
                    "render",
                    "--words",
                    str(words_path),
                    "--fixations",
                    str(fix_path),
                    "--list-trials",
                ]
            )
        assert "Text ID" in str(excinfo.value)


class TestMultipart:
    def test_screens_join_by_text_and_screen(self):
        """A multipart Words table keys each screen's boxes by (text, screen);
        a reading takes the boxes of its own screen of its own text."""
        words = pd.DataFrame(
            {
                "text": ["A", "A", "A"],
                "page": ["p1", "p1", "p2"],
                "wid": [0, 1, 0],
                "label": ["one", "two", "three"],
                "L": [0.0, 50.0, 0.0],
                "R": [40.0, 90.0, 40.0],
                "T": [0.0, 0.0, 0.0],
                "B": [20.0, 20.0, 20.0],
            }
        )
        fixations = pd.DataFrame(
            {
                "subj": ["r1", "r1", "r2"],
                "trial": ["r1_A", "r1_A", "r2_A"],
                "text": ["A", "A", "A"],
                "page": ["p1", "p2", "p2"],
                "fx": [10.0, 10.0, 10.0],
                "fy": [5.0, 5.0, 5.0],
                "dur": [100, 100, 100],
            }
        )
        words_norm, _ = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={
                "trial": "text",
                "text_id": "text",
                "screen_id": "page",
                "word_id": "wid",
                "text": "label",
                "left": "L",
                "right": "R",
                "top": "T",
                "bottom": "B",
            },
            fix_schema={
                "participant": "subj",
                "trial": "trial",
                "text_id": "text",
                "screen_id": "page",
                "x": "fx",
                "y": "fy",
                "duration": "dur",
            },
            names="canonical",
        )
        r1 = words_norm[words_norm["participant_id"] == "r1"]
        assert sorted(r1["text"]) == ["one", "three", "two"]
        r2 = words_norm[words_norm["participant_id"] == "r2"]
        # r2 read only page 2, so only page 2's boxes are theirs.
        assert r2["text"].tolist() == ["three"]
        assert set(r2["trial_id"]) == {"r2_A"}


def test_the_join_is_one_merge_at_corpus_scale():
    """The join runs on ~1M-row corpora: planned over distinct keys and done
    as one merge. 100k fixations over 2,000 readings take a fraction of a
    second; the 5 s bound only catches a per-reading Python loop coming back
    (tens of seconds here) without flaking on a slow CI runner."""
    import time

    n_texts, n_readers, n_words = 40, 50, 100
    words = pd.DataFrame(
        {
            "participant_id": data_module.STIMULUS_PARTICIPANT,
            data_module.STIMULUS_WORDS_FLAG: True,
            "trial_id": [f"t{t}" for t in range(n_texts) for _ in range(n_words)],
            "text_id": [f"t{t}" for t in range(n_texts) for _ in range(n_words)],
            "word_id": [w for _ in range(n_texts) for w in range(n_words)],
            "x": 0.0,
        }
    )
    readings = [(f"r{r}", f"t{t}") for r in range(n_readers) for t in range(n_texts)]
    fixations = pd.DataFrame(
        {
            "participant_id": [r for r, _ in readings for _ in range(50)],
            "trial_id": [f"{r}_{t}" for r, t in readings for _ in range(50)],
            "text_id": [t for _, t in readings for _ in range(50)],
        }
    )
    start = time.perf_counter()
    out = data_module.broadcast_stimulus_words(words, fixations)
    elapsed = time.perf_counter() - start
    assert len(out) == n_texts * n_readers * n_words
    assert elapsed < 5.0, elapsed


def _boxes(words: pd.DataFrame, reader: str, trial: str) -> list:
    return extract_trial(words, reader, trial)["text"].tolist()


_EDGE_SCHEMA = {
    "word_id": "wid",
    "text": "label",
    "left": "L",
    "right": "R",
    "top": "T",
    "bottom": "B",
}
_FIX_SCHEMA = {
    "participant": "subj",
    "trial": "trial",
    "x": "fx",
    "y": "fy",
    "duration": "dur",
}


def _aoi(trials, texts, labels) -> pd.DataFrame:
    """One box per Words-table trial."""
    n = len(trials)
    return pd.DataFrame(
        {
            "trial": trials,
            "text": texts,
            "wid": [0] * n,
            "label": labels,
            "L": [0.0] * n,
            "R": [40.0] * n,
            "T": [0.0] * n,
            "B": [20.0] * n,
        }
    )


def _fix(subjects, trials, texts, **extra) -> pd.DataFrame:
    n = len(subjects)
    return pd.DataFrame(
        {
            "subj": subjects,
            "trial": trials,
            "text": texts,
            "fx": [10.0] * n,
            "fy": [5.0] * n,
            "dur": [100] * n,
            **extra,
        }
    )


class TestPerReadingRule:
    """The key is chosen per reading — its exact trial id, then the id it had
    before a repeat's `_r2`, then its unambiguous Text ID."""

    def test_each_reading_uses_its_own_route(self):
        """One reading matches only by trial id, the others only by Text ID; a
        dataset-wide key would have left the first without boxes."""
        words = _aoi(["A", "B", "C"], ["tA", "tB", "tC"], ["a", "b", "c"])
        fixations = _fix(
            ["p1", "p1", "p2", "p3"], ["A", "q1", "q2", "q3"], ["xx", "tB", "tB", "tC"]
        )
        w, _ = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
            fix_schema={**_FIX_SCHEMA, "text_id": "text"},
            names="canonical",
        )
        assert _boxes(w, "p1", "A") == ["a"]
        assert _boxes(w, "p1", "q1") == ["b"]
        assert _boxes(w, "p2", "q2") == ["b"]
        assert _boxes(w, "p3", "q3") == ["c"]

    def test_the_mixed_route_is_described(self):
        words = normalize(
            TableKind.WORDS,
            _aoi(["A", "B"], ["tA", "tB"], ["a", "b"]),
            {**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS,
            _fix(["p1", "p2"], ["A", "q2"], ["tA", "tB"]),
            {**_FIX_SCHEMA, "text_id": "text"},
        ).frame
        join = plan_stimulus_join(words, fixations)
        assert (join.key, join.by_trial, join.by_text) == ("mixed", 1, 1)
        assert "Trial ID (1) and by Text ID (1)" in join.describe()
        assert "all 2 trials have word boxes" in join.describe()

    def test_a_repeat_keeps_its_boxes_under_a_coarser_text_id(self):
        """Trial = paragraph, Text ID = article (two paragraphs per article):
        the article is ambiguous, and the `_r2` repeat of a paragraph must
        still find its paragraph's boxes."""
        words = _aoi(["a1p1", "a1p2"], ["a1", "a1"], ["first", "second"])
        fixations = _fix(
            ["r1", "r1", "r1"],
            ["a1p1", "a1p2", "a1p1"],
            ["a1", "a1", "a1"],
            TRIAL_INDEX=[1, 2, 3],
        )
        w, f = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
            fix_schema={**_FIX_SCHEMA, "text_id": "text"},
            names="canonical",
        )
        assert set(f["trial_id"]) == {"a1p1", "a1p2", "a1p1_r2"}
        assert _boxes(w, "r1", "a1p1") == ["first"]
        assert _boxes(w, "r1", "a1p1_r2") == ["first"]
        assert _boxes(w, "r1", "a1p2") == ["second"]
        # The bookkeeping column stays on the fixations, never on the words.
        assert data_module.BASE_TRIAL_ID not in w.columns

    def test_only_the_ambiguous_texts_are_left_out(self):
        """One text id over two AOI trials disables that text, not the Text ID
        join for every text; the warning names it."""
        words = _aoi(["T1", "T2", "T3"], ["X", "X", "Y"], ["x1", "x2", "y"])
        fixations = _fix(["r1", "r2"], ["r1_Y", "r2_X"], ["Y", "X"])
        with pytest.warns(UserWarning, match="'X'"):
            w, _ = sps.load_scanpath_data(
                words=words,
                fixations=fixations,
                word_schema={**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
                fix_schema={**_FIX_SCHEMA, "text_id": "text"},
                names="canonical",
            )
        assert _boxes(w, "r1", "r1_Y") == ["y"]
        assert _boxes(w, "r2", "r2_X") == []


class TestZeroPadding:
    """The zero-padding reconciliation runs before the join, and the join the
    wizard reports is the one that ran."""

    def test_the_reported_join_is_the_one_made_after_padding(self):
        words = normalize(
            TableKind.WORDS,
            _aoi(["7"], ["7"], ["seven"]),
            {**_EDGE_SCHEMA, "trial": "trial"},
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS, _fix(["p1"], ["007"], ["007"]), _FIX_SCHEMA
        ).frame
        w, _f, join = data_module.harmonize_frames_with_join(words, fixations)
        assert join is not None and join.matched == join.readings == 1
        assert _boxes(w, "p1", "007") == ["seven"]

    def test_the_wizards_cached_normalization_reports_it_too(self):
        from scanpath_studio import uploads

        words = _aoi(["7"], ["7"], ["seven"])
        fixations = _fix(["p1"], ["007"], ["007"])
        pair = uploads.normalize_pair(
            words,
            {**_EDGE_SCHEMA, "trial": "trial"},
            fixations,
            _FIX_SCHEMA,
        )
        assert pair.join.matched == pair.join.readings == 1
        assert _boxes(pair.words, "p1", "007") == ["seven"]

    def test_a_zero_padded_text_id_is_reconciled(self):
        words = _aoi(["stim"], ["7"], ["seven"])
        fixations = _fix(["p1"], ["p1_stim"], ["007"])
        w, _ = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
            fix_schema={**_FIX_SCHEMA, "text_id": "text"},
            names="canonical",
        )
        assert _boxes(w, "p1", "p1_stim") == ["seven"]


class TestHeadlessSurfaces:
    def test_a_partial_join_warns_api_callers(self):
        fixations = _reader_fixations()
        fixations.loc[fixations["participant_id"] == "l42", "unique_paragraph_id"] = (
            "unknown"
        )
        with pytest.warns(UserWarning, match="2 of 4 trials have word boxes"):
            sps.load_scanpath_data(
                words=_text_words(), fixations=fixations, names="canonical"
            )

    def _run_cli(self, tmp_path, fixations):
        import subprocess
        import sys

        words_path = tmp_path / "words.csv"
        fix_path = tmp_path / "fix.csv"
        _text_words().to_csv(words_path, index=False)
        fixations.to_csv(fix_path, index=False)
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "scanpath_studio",
                "render",
                "--words",
                str(words_path),
                "--fixations",
                str(fix_path),
                "--list-trials",
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )

    def test_the_cli_prints_a_partial_join(self, tmp_path):
        fixations = _reader_fixations()
        fixations.loc[fixations["participant_id"] == "l42", "unique_paragraph_id"] = (
            "unknown"
        )
        result = self._run_cli(tmp_path, fixations)
        assert result.returncode == 0, result.stderr
        assert "2 of 4 trials have word boxes" in result.stderr

    def test_the_cli_refusal_names_the_schema_flags(self, tmp_path):
        result = self._run_cli(
            tmp_path, _reader_fixations().assign(unique_paragraph_id="other")
        )
        assert result.returncode != 0
        assert "Text ID" in result.stderr
        assert "--word-schema" in result.stderr and "--fix-schema" in result.stderr


class TestTrialIdMatchesStand:
    """An exact trial-id match (or `_base_trial_id`) always wins; a Text ID
    never moves a reading's boxes."""

    _PARAGRAPHS = _aoi(
        ["1", "2", "3", "4"], ["1", "2", "3", "4"], ["p1", "p2", "p3", "p4"]
    )

    def _load(self, words, fixations, *, word_text, fix_text):
        return sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={
                **_EDGE_SCHEMA,
                "trial": "trial",
                **({"text_id": "text"} if word_text else {}),
            },
            fix_schema={**_FIX_SCHEMA, **({"text_id": "text"} if fix_text else {})},
            names="canonical",
        )

    def test_a_coarser_fixations_text_id_moves_no_boxes(self):
        """Fixations map Text ID = article (1,1,2,2) over AOI paragraphs 1-4
        with no Text ID: every paragraph keeps its own boxes."""
        fixations = _fix(["r"] * 4, ["1", "2", "3", "4"], ["1", "1", "2", "2"])
        w, _ = self._load(self._PARAGRAPHS, fixations, word_text=False, fix_text=True)
        for trial in ("1", "2", "3", "4"):
            assert _boxes(w, "r", trial) == [f"p{trial}"], trial

    def test_an_aoi_only_text_id_moves_no_boxes(self):
        """The reverse: Text ID mapped on the AOI side only."""
        words = _aoi(
            ["1", "2", "3", "4"], ["1", "1", "2", "2"], ["p1", "p2", "p3", "p4"]
        )
        fixations = _fix(["r"] * 4, ["1", "2", "3", "4"], ["x"] * 4)
        w, _ = self._load(words, fixations, word_text=True, fix_text=False)
        for trial in ("1", "2", "3", "4"):
            assert _boxes(w, "r", trial) == [f"p{trial}"], trial

    def test_text_ids_at_different_grains_warn_and_move_nothing(self):
        """Both sides map a real Text ID, at different grains with overlapping
        values: the trial-id matches stand, and the disagreement is warned about
        with an example, never shown as a clean success."""
        words = _aoi(
            ["1", "2", "3", "4"], ["1", "2", "3", "4"], ["p1", "p2", "p3", "p4"]
        )
        words["text"] = ["t1", "t2", "t3", "t4"]
        fixations = _fix(["r"] * 4, ["1", "2", "3", "4"], ["t1", "t1", "t2", "t2"])
        with pytest.warns(data_module.StimulusJoinWarning, match="different Text ID"):
            w, _ = self._load(words, fixations, word_text=True, fix_text=True)
        for trial in ("1", "2", "3", "4"):
            assert _boxes(w, "r", trial) == [f"p{trial}"], trial
        join = plan_stimulus_join(
            normalize(
                TableKind.WORDS,
                words,
                {**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
            ).frame,
            normalize(
                TableKind.FIXATIONS, fixations, {**_FIX_SCHEMA, "text_id": "text"}
            ).frame,
        )
        assert (join.by_trial, join.by_text, join.text_mismatches) == (4, 0, 3)
        assert join.needs_warning
        assert "'t1' against 't2'" in join.describe()

    def test_presentation_order_trial_ids_keep_their_match_and_warn(self):
        words = _aoi(["1", "5"], ["t1", "t5"], ["one", "five"])
        fixations = _fix(["A", "B"], ["1", "1"], ["t5", "t1"])
        with pytest.warns(data_module.StimulusJoinWarning, match="different Text ID"):
            w, _ = self._load(words, fixations, word_text=True, fix_text=True)
        assert _boxes(w, "A", "1") == ["one"]
        assert _boxes(w, "B", "1") == ["one"]


class TestMultipartScreens:
    _WS = {**_EDGE_SCHEMA, "trial": "trial", "text_id": "text", "screen_id": "page"}
    _FS = {**_FIX_SCHEMA, "text_id": "text", "screen_id": "page"}

    def test_a_missing_screen_is_named(self):
        words = _aoi(["A", "A"], ["tA", "tA"], ["one", "two"]).assign(page=["p1", "p2"])
        fixations = _fix(["r1", "r1"], ["A", "A"], ["tA", "tA"]).assign(
            page=["p1", "p9"]
        )
        with pytest.raises(StimulusJoinError) as err:
            sps.load_scanpath_data(
                words=words,
                fixations=fixations,
                word_schema=self._WS,
                fix_schema=self._FS,
                names="canonical",
            )
        text = str(err.value)
        assert "with no boxes for that screen ('p9')" in text
        assert "neither a Trial ID nor a Text ID" not in text

    def test_blank_screens_still_pair_with_blank_screens(self):
        words = _aoi(["A", "A"], ["tA", "tA"], ["one", "two"]).assign(page=["p1", None])
        fixations = _fix(["r1", "r1"], ["r1_A", "r1_A"], ["tA", "tA"]).assign(
            page=["p1", None]
        )
        w, _ = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema=self._WS,
            fix_schema=self._FS,
            names="canonical",
        )
        assert sorted(w["text"]) == ["one", "two"]


class TestReservedColumns:
    def test_an_uploaded_column_with_an_internal_name_is_ignored(self, caplog):
        """Dropped before anything reads it, and quietly: the names are the
        pipeline's own, so the usual source is a table it wrote, re-loaded."""
        import logging
        import warnings

        words = _aoi(["A", "B"], ["tA", "tB"], ["a", "b"]).assign(
            _aoi_trial_id=["B", "A"]
        )
        fixations = _fix(["r1", "r2"], ["A", "B"], ["tA", "tB"]).assign(
            _base_trial_id=["B", "A"]
        )
        with (
            warnings.catch_warnings(),
            caplog.at_level(logging.INFO, "scanpath_studio.data"),
        ):
            warnings.simplefilter("error", UserWarning)
            w, f = sps.load_scanpath_data(
                words=words,
                fixations=fixations,
                word_schema={**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
                fix_schema={**_FIX_SCHEMA, "text_id": "text"},
                names="canonical",
            )
        assert data_module.BASE_TRIAL_ID not in f.columns
        assert _boxes(w, "r1", "A") == ["a"]
        assert _boxes(w, "r2", "B") == ["b"]
        assert set(w[data_module.AOI_TRIAL_ID]) == {"A", "B"}
        assert "Scanpath Studio's own bookkeeping" in caplog.text

    def test_re_loading_a_table_the_api_wrote_is_silent(self, tmp_path):
        import warnings

        w, f = sps.load_scanpath_data(
            words=_text_words(), fixations=_reader_fixations(), names="canonical"
        )
        w.to_csv(tmp_path / "w.csv", index=False)
        f.to_csv(tmp_path / "f.csv", index=False)
        with warnings.catch_warnings():
            warnings.simplefilter("error", UserWarning)
            again, _ = sps.load_scanpath_data(
                words=tmp_path / "w.csv",
                fixations=tmp_path / "f.csv",
                names="canonical",
            )
        assert not again.empty


class TestMessages:
    def test_counts_are_singular_when_one(self):
        words = normalize(
            TableKind.WORDS,
            _aoi(["A"], ["tA"], ["a"]),
            {**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS,
            _fix(["p1", "p2"], ["A", "zz"], ["tA", "nope"]),
            {**_FIX_SCHEMA, "text_id": "text"},
        ).frame
        text = plan_stimulus_join(words, fixations).describe()
        assert "1 of 2 trials have word boxes" in text
        assert "1 trial shares neither a Trial ID nor a Text ID" in text

    def test_readings_left_out_by_an_ambiguous_text_are_told_why(self):
        words = normalize(
            TableKind.WORDS,
            _aoi(["T1", "T2", "T3"], ["X", "X", "Y"], ["x1", "x2", "y"]),
            {**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS,
            _fix(["r1", "r2", "r3"], ["r1_Y", "r2_X", "r3_Q"], ["Y", "X", "Q"]),
            {**_FIX_SCHEMA, "text_id": "text"},
        ).frame
        join = plan_stimulus_join(words, fixations)
        assert (join.matched, join.ambiguous_readings) == (1, 1)
        text = join.describe()
        assert "1 trial shares neither" in text
        assert (
            "1 trial names a Text ID that the Words table gives to more than one"
            in text
        )
        assert "'X'" in text and "cannot tell which trial's boxes" in text

    def test_a_multipart_partial_join_is_refused_up_front(self):
        """Every screen a reading has fixations on needs its boxes, so a
        multipart partial join is refused here, not later as "orphan screens"."""
        words = _aoi(["A", "A"], ["tA", "tA"], ["one", "two"]).assign(page=["p1", "p2"])
        fixations = _fix(["r1", "r1"], ["r1_A", "r1_A"], ["tA", "tA"]).assign(
            page=["p1", "p3"]
        )
        with pytest.raises(StimulusJoinError, match="1 of 2 trial screens") as err:
            sps.load_scanpath_data(
                words=words,
                fixations=fixations,
                word_schema={
                    **_EDGE_SCHEMA,
                    "trial": "trial",
                    "text_id": "text",
                    "screen_id": "page",
                },
                fix_schema={**_FIX_SCHEMA, "text_id": "text", "screen_id": "page"},
                names="canonical",
            )
        assert "multipart dataset needs boxes for every screen" in str(err.value)
        assert "orphan" not in str(err.value)


class TestInternalColumns:
    def test_base_trial_id_is_written_on_fixations_only(self):
        repeated = _aoi(["a", "a"], ["a", "a"], ["x", "y"]).assign(
            subj=["r1", "r1"], TRIAL_INDEX=[1, 2]
        )
        w = normalize(
            TableKind.WORDS,
            repeated,
            {**_EDGE_SCHEMA, "trial": "trial", "participant": "subj"},
        ).frame
        assert set(w["trial_id"]) == {"a", "a_r2"}
        assert data_module.BASE_TRIAL_ID not in w.columns
        f = normalize(
            TableKind.FIXATIONS,
            _fix(["r1", "r1"], ["a", "a"], ["a", "a"], TRIAL_INDEX=[1, 2]),
            _FIX_SCHEMA,
        ).frame
        assert set(f[data_module.BASE_TRIAL_ID]) == {"a"}

    def test_exports_and_chips_leave_them_out(self):
        import io
        import zipfile

        from scanpath_studio import export, trial_filters_ui

        w, f = sps.load_scanpath_data(
            words=_text_words(), fixations=_reader_fixations(), names="canonical"
        )
        assert data_module.AOI_TRIAL_ID in w.columns
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            export._write_table(zf, "words.csv", w, "csv")
        with zipfile.ZipFile(buf) as zf:
            header = zf.read("words.csv").decode().splitlines()[0].split(",")
        assert not set(header) & data_module.INTERNAL_COLUMNS
        trial_level = trial_filters_ui._trial_level_columns(w, f)
        assert data_module.AOI_TRIAL_ID in trial_level  # constant per trial …
        options = trial_filters_ui._chip_field_options(w, f, trial_level)
        assert not set(options) & data_module.INTERNAL_COLUMNS  # … yet never offered


def test_no_field_picker_offers_an_internal_column():
    """The hover pickers, the Q&A / span candidates and the comparison fields
    all draw from `data.user_columns`."""
    from scanpath_studio import controls, tabs

    w, f = sps.load_scanpath_data(
        words=_text_words(), fixations=_reader_fixations(), names="canonical"
    )
    f = f.assign(**{data_module.BASE_TRIAL_ID: f["trial_id"]})
    assert data_module.AOI_TRIAL_ID in w.columns
    internal = data_module.INTERNAL_COLUMNS
    assert not set(controls.hover_field_options(w, words=True)) & internal
    assert not set(controls.hover_field_options(f)) & internal
    trial = w[w["trial_id"] == w["trial_id"].iloc[0]]
    spans, qa = tabs._stimulus_field_candidates(trial)
    assert not (set(spans) | set(qa)) & internal
    assert not set(data_module.user_columns(f)) & internal


class TestTextIdMappedSignal:
    """Whether a Text ID was mapped comes from the schema (`data.TEXT_ID_MAPPED`),
    not from its values."""

    def test_a_mapped_text_id_equal_to_the_trial_ids_still_joins(self):
        """AOI trials 1, 2 with texts alpha, beta; the fixations' trial *is*
        the text (alpha, beta) and Text ID is mapped to that column."""
        words = _aoi(["1", "2"], ["alpha", "beta"], ["a", "b"])
        fixations = _fix(["r1", "r2"], ["alpha", "beta"], ["alpha", "beta"])
        w, f = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
            fix_schema={**_FIX_SCHEMA, "trial": "text", "text_id": "text"},
            names="canonical",
        )
        assert f[data_module.TEXT_ID_MAPPED].all()
        assert _boxes(w, "r1", "alpha") == ["a"]
        assert _boxes(w, "r2", "beta") == ["b"]

    def test_an_unmapped_text_id_is_flagged_as_the_fallback(self):
        f = normalize(
            TableKind.FIXATIONS, _fix(["r1"], ["t1"], ["x"]), _FIX_SCHEMA
        ).frame
        assert not f[data_module.TEXT_ID_MAPPED].any()
        assert data_module._text_is_fallback(f)

    def test_the_flag_survives_an_edit_dataset_remap(self):
        f = normalize(
            TableKind.FIXATIONS,
            _fix(["r1"], ["t1"], ["t1"]),
            {**_FIX_SCHEMA, "text_id": "text"},
        ).frame
        remapped = data_module.remap_normalized_frame(
            f,
            {
                "participant": "participant_id",
                "trial": "trial_id",
                "text_id": "text_id",
                "x": "x",
                "y": "y",
                "duration": "duration_ms",
            },
            kind="fixations",
        ).frame
        assert remapped[data_module.TEXT_ID_MAPPED].all()

    def test_zero_padding_keeps_a_fallback_text_id_a_fallback(self):
        """AOI trial "007" with text "T7"; fixations trial 7 (an int) and no
        Text ID. Padding the trial id pads its fallback text id too, so
        nothing reads "7" as a real Text ID and no warning is raised; the
        reading then takes its text from the Words table."""
        import warnings

        words = _aoi(["007"], ["T7"], ["seven"])
        fixations = _fix(["r1"], [7], ["unused"])
        with warnings.catch_warnings():
            warnings.simplefilter("error", data_module.StimulusJoinWarning)
            w, f = sps.load_scanpath_data(
                words=words,
                fixations=fixations,
                word_schema={**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
                fix_schema=_FIX_SCHEMA,
                names="canonical",
            )
        assert set(f["trial_id"]) == set(f[data_module.TEXT_ID_FALLBACK]) == {"007"}
        assert set(f["text_id"]) == {"T7"}
        assert _boxes(w, "r1", "007") == ["seven"]

    def test_zero_padding_without_the_flag_pads_the_copied_text_id(self):
        words = normalize(
            TableKind.WORDS,
            _aoi(["007"], ["T7"], ["seven"]),
            {**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
        ).frame
        fixations = normalize(
            TableKind.FIXATIONS, _fix(["r1"], [7], ["u"]), _FIX_SCHEMA
        ).frame.drop(columns=[data_module.TEXT_ID_MAPPED])
        _w, f, join = data_module.harmonize_frames_with_join(words, fixations)
        assert set(f[data_module.TEXT_ID_FALLBACK]) == {"007"}
        assert not join.needs_warning


class TestReadingTextsFromWords:
    """A fixation report that maps no Text ID beside a Words table that does:
    each reading takes its text from the Words table (`data.text_column`
    then names it on the fixations and the trial picker's rows)."""

    @staticmethod
    def _load(texts=("A", "A")):
        words = _aoi(["t1", "t2"], list(texts), ["one", "two"])
        fixations = _fix(["r1", "r2"], ["t1", "t2"], ["unused", "unused"])
        return sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
            fix_schema=_FIX_SCHEMA,
            names="canonical",
        )

    def test_the_fixations_take_the_words_texts(self):
        from scanpath_studio.trial_picker import build_combo_options_for

        _w, f = self._load()
        assert f["text_id"].tolist() == ["A", "A"]
        assert f[data_module.TEXT_ID_MAPPED].all()
        assert data_module.text_column(f) == "text_id"
        combos, _, _ = build_combo_options_for(f)
        assert data_module.text_column(combos) == "text_id"
        assert set(combos["text_id"]) == {"A"}

    def test_harmonizing_again_takes_the_texts_afresh(self):
        """✏️ Edit dataset harmonizes the stored frames again: a Words table
        whose Text ID changed gives its new texts, one that lost it gives
        the fallback back."""
        w, f = self._load()
        _w, again = data_module.harmonize_frames(w, f)
        assert again["text_id"].tolist() == ["A", "A"]
        _w, renamed = data_module.harmonize_frames(w.assign(text_id="B"), f)
        assert renamed["text_id"].tolist() == ["B", "B"]
        unmapped = w.assign(**{data_module.TEXT_ID_MAPPED: False})
        _w, back = data_module.harmonize_frames(unmapped, f)
        assert back["text_id"].tolist() == ["t1", "t2"]
        assert data_module.text_column(back) is None
        assert data_module.TEXT_ID_FALLBACK not in back

    def test_one_reading_without_a_single_text_keeps_every_fallback(self):
        """All or nothing: a reading left on its trial id would pass for a
        text of that name beside the others' real texts."""
        w, f = self._load()
        mixed = pd.concat(
            [w, w[w["trial_id"] == "t1"].assign(text_id="other")], ignore_index=True
        )
        _w, fixed = data_module.harmonize_frames(mixed, f)
        assert fixed["text_id"].tolist() == ["t1", "t2"]
        assert data_module.text_column(fixed) is None

    def test_an_edit_mapping_the_fixations_text_id_wins(self):
        """✏️ Edit dataset maps the fixations' own Text ID onto a kept column:
        the save gives what adding the files with that mapping gives."""
        words = _aoi(["t1", "t2"], ["A", "A"], ["one", "two"])
        fixations = _fix(["r1", "r2"], ["t1", "t2"], ["S1", "S2"])
        word_schema = {**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"}
        w, f = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema=word_schema,
            fix_schema=_FIX_SCHEMA,
            keep_columns=["text"],
            names="canonical",
        )
        assert f["text_id"].tolist() == ["A", "A"]
        remapped = data_module.remap_normalized_frame(
            f,
            {
                "participant": "participant_id",
                "trial": "trial_id",
                "text_id": "text",
                "x": "x",
                "y": "y",
                "duration": "duration_ms",
            },
            kind="fixations",
        ).frame
        _w, saved = data_module.harmonize_frames(w, remapped)
        assert saved["text_id"].tolist() == ["S1", "S2"]
        assert data_module.TEXT_ID_FALLBACK not in saved

    def test_an_edit_keeping_the_proposal_takes_the_texts_afresh(self):
        w, f = self._load()
        proposal = {
            "participant": "participant_id",
            "trial": "trial_id",
            "text_id": "text_id",
            "x": "x",
            "y": "y",
            "duration": "duration_ms",
        }
        remapped = data_module.remap_normalized_frame(
            f, proposal, kind="fixations"
        ).frame
        _w, saved = data_module.harmonize_frames(w.assign(text_id="B"), remapped)
        assert saved["text_id"].tolist() == ["B", "B"]

    def test_the_fixations_text_id_says_where_it_came_from(self):
        words = data_module.normalize(
            TableKind.WORDS,
            _aoi(["t1"], ["A"], ["one"]),
            {**_EDGE_SCHEMA, "trial": "trial", "text_id": "text"},
        )
        fixations = data_module.normalize(
            TableKind.FIXATIONS, _fix(["r1"], ["t1"], ["u"]), _FIX_SCHEMA
        )
        pair = data_module.harmonize_pair(words, fixations)
        names = pair.names["fixations"]
        assert names.source("text_id").note == (
            "the trial ID, replaced by each reading's text from the Words table"
        )
        # ✏️ Edit dataset notes it again: once, and only while it holds.
        assert data_module.note_reading_texts(names, pair.fixations) == names
        reverted = data_module._drop_adopted_texts(pair.fixations)
        back = data_module.note_reading_texts(names, reverted)
        assert back.source("text_id").note == "the trial ID"


class TestRepeatBases:
    def test_only_the_suffixes_the_disambiguation_writes_count(self):
        fixations = pd.DataFrame(
            {
                "participant_id": ["r1"] * 5,
                "trial_id": ["a", "a_r2", "a_r1", "a_r0", "a_r02"],
            }
        )
        assert data_module.repeat_bases(fixations) == {("r1", "a_r2"): "a"}

    def test_a_repeat_is_keyed_per_reader(self):
        """r2 has a trial genuinely named `a_r2` and no `a`: it is no repeat."""
        fixations = pd.DataFrame(
            {"participant_id": ["r1", "r1", "r2"], "trial_id": ["a", "a_r2", "a_r2"]}
        )
        assert data_module.repeat_bases(fixations) == {("r1", "a_r2"): "a"}


class TestRepeatIdsNeverMeetARealTrial:
    """A repeat's generated id is written looking at the participant's other
    trials; otherwise two readings of `a` beside a recorded trial `a_r2` would
    give `a`, `a_r2`, `a_r2` — two readings merged into one scanpath."""

    def _fixations(self) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "participant_id": ["p", "p", "p"],
                "trial_id": ["a", "a", "a_r2"],
                "TRIAL_INDEX": [1, 2, 3],
                "x": [10, 20, 30],
                "y": [10, 10, 10],
                "duration_ms": [100, 100, 100],
                "timestamp_ms": [0, 0, 0],
            }
        )

    _SCHEMA = {
        "participant": "participant_id",
        "trial": "trial_id",
        "text_id": None,
        "duration": "duration_ms",
        "x": "x",
        "y": "y",
    }

    def test_three_readings_stay_three(self):
        normalized = normalize(
            TableKind.FIXATIONS, self._fixations(), self._SCHEMA
        ).frame
        assert normalized["trial_id"].tolist() == ["a", "a__r2", "a_r2"]
        keys = normalized[["participant_id", "trial_id"]].drop_duplicates()
        assert len(keys) == 3
        # The repeat still names what it re-read, for the stimulus join.
        assert normalized[data_module.BASE_TRIAL_ID].tolist() == ["a", "a", "a_r2"]
        # A repeat with no collision keeps its `_r2` exactly.
        plain = normalize(
            TableKind.FIXATIONS, self._fixations().iloc[:2], self._SCHEMA
        ).frame
        assert plain["trial_id"].tolist() == ["a", "a_r2"]

    def test_the_separator_lengthens_until_it_is_free(self):
        """Never onto a recorded id, nor onto another repeat's plain `_rN`:
        `a_`'s repeat is `a__r2`, so `a`'s cannot be."""
        fixations = _fix(
            ["p"] * 6,
            ["a_", "a_", "a", "a", "a_r2", "b"],
            ["x"] * 6,
            TRIAL_INDEX=[1, 2, 3, 4, 5, 6],
        )
        out = (
            normalize(TableKind.FIXATIONS, fixations, _FIX_SCHEMA)
            .frame["trial_id"]
            .tolist()
        )
        assert out == ["a_", "a__r2", "a", "a___r2", "a_r2", "b"]
        assert len(set(out)) == len(out)

    def test_each_participant_is_checked_on_its_own(self):
        """Another reader's `a_r2` is no collision."""
        fixations = _fix(
            ["p", "p", "q"], ["a", "a", "a_r2"], ["x"] * 3, TRIAL_INDEX=[1, 2, 1]
        )
        out = (
            normalize(TableKind.FIXATIONS, fixations, _FIX_SCHEMA)
            .frame["trial_id"]
            .tolist()
        )
        assert out == ["a", "a_r2", "a_r2"]

    def test_words_and_fixations_agree_and_keep_their_own_boxes(self):
        """Per-reader AOI rows go through the same respelling, so each reading
        keeps the boxes recorded with it after harmonization."""
        words = _aoi(["a", "a", "a_r2"], ["a", "a", "a_r2"], ["one", "two", "three"])
        words = words.assign(subj="p", TRIAL_INDEX=[1, 2, 3])
        fixations = _fix(
            ["p"] * 3, ["a", "a", "a_r2"], ["a", "a", "a_r2"], TRIAL_INDEX=[1, 2, 3]
        )
        w, f = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={**_EDGE_SCHEMA, "trial": "trial", "participant": "subj"},
            fix_schema=_FIX_SCHEMA,
            names="canonical",
        )
        assert set(f["trial_id"]) == {"a", "a__r2", "a_r2"}
        assert set(w["trial_id"]) == set(f["trial_id"])
        assert _boxes(w, "p", "a") == ["one"]
        assert _boxes(w, "p", "a__r2") == ["two"]
        assert _boxes(w, "p", "a_r2") == ["three"]

    def test_a_stimulus_table_still_reaches_the_repeat(self):
        """The respelled repeat joins the text it re-read by `_base_trial_id`;
        the recorded `a_r2` keeps its own boxes."""
        words = _aoi(["a", "a_r2"], ["a", "a_r2"], ["first", "other"])
        fixations = _fix(
            ["p"] * 3, ["a", "a", "a_r2"], ["a", "a", "a_r2"], TRIAL_INDEX=[1, 2, 3]
        )
        w, f = sps.load_scanpath_data(
            words=words,
            fixations=fixations,
            word_schema={**_EDGE_SCHEMA, "trial": "trial"},
            fix_schema=_FIX_SCHEMA,
            names="canonical",
        )
        assert set(f["trial_id"]) == {"a", "a__r2", "a_r2"}
        assert _boxes(w, "p", "a") == ["first"]
        assert _boxes(w, "p", "a__r2") == ["first"]
        assert _boxes(w, "p", "a_r2") == ["other"]
