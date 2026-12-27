"""Comprehension question input independent of the Scanpath view."""

import json

import pytest

from scanpath_studio.ui.comprehension import parse_comprehension_questions


class TestComprehensionQuestionShape:
    """Valid JSON of the wrong shape is skipped, never raised on."""

    @pytest.mark.parametrize(
        "raw",
        [
            '{"question": "Where?"}',
            '"just a string"',
            "42",
            "true",
            '[null, 3, "x"]',
            '[{"question": ["a"]}]',
            '[{"condition": {"a": 1}}]',
            '[{"target": 5, "distractors": "not a list"}]',
            '[{"distractors": [{"a": 1}]}]',
            "{not json",
        ],
    )
    def test_malformed_input_is_skipped(self, raw):
        questions, skipped = parse_comprehension_questions(raw)
        assert questions == []
        assert skipped >= 1

    def test_valid_questions_keep_order_target_and_distractors(self):
        raw = json.dumps(
            [
                {
                    "question_no": 2,
                    "question": "Where?",
                    "target": "Here",
                    "distractors": ["There", None, 3],
                    "condition": "nan",
                },
                "junk",
                {"question": "Who?", "target": None},
            ]
        )
        questions, skipped = parse_comprehension_questions(raw)
        assert skipped == 1
        assert [q.question for q in questions] == ["Where?", "Who?"]
        assert questions[0].number == "2" and questions[1].number == "3"
        assert questions[0].target == "Here"
        assert questions[0].distractors == ("There", "3")
        assert questions[0].condition == ""

    @pytest.mark.parametrize("raw", ["[]", "{}", "null", '""'])
    def test_empty_is_quiet(self, raw):
        assert parse_comprehension_questions(raw) == ([], 0)
