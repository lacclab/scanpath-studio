"""Options taken as one TypedDict are refused the way a signature refuses them."""

from __future__ import annotations

from typing import Required, TypedDict

import pandas as pd
import pytest

from scanpath_studio.shared.keyword_check import check_keywords
from scanpath_studio.ui.mapping_ui import column_mapping_ui


class _Options(TypedDict, total=False):
    a: Required[int]
    b: int


def test_known_keywords_pass():
    check_keywords({"a": 1}, _Options, ("a",), "f")


def test_an_unknown_keyword_is_refused():
    with pytest.raises(
        TypeError, match=r"f\(\) got an unexpected keyword argument 'c'"
    ):
        check_keywords({"a": 1, "c": 2}, _Options, (), "f")


def test_a_missing_required_keyword_is_refused():
    with pytest.raises(TypeError, match=r"f\(\) missing required keyword argument 'a'"):
        check_keywords({"b": 1}, _Options, ("a",), "f")


def test_the_mapping_form_refuses_a_misspelt_option():
    with pytest.raises(
        TypeError, match="unexpected keyword argument 'columns_per_rows'"
    ):
        column_mapping_ui(
            pd.DataFrame({"x": [1]}),
            table_label="Fixations",
            state_key_prefix="p",
            field_specs=[],
            proposed={},
            columns_per_rows=2,
        )
