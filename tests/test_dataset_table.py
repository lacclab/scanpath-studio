"""What a row of 📂 Available datasets says, and how the list orders.

The row model (`scanpath_studio.ui.dataset_table`) is pure, so every rule —
grouped numbers, a reason in place of every missing count, zero only
when it was measured, numeric sorting with the gaps last, a list that does not
move when the open dataset changes — is checked here without booting the app.
The AppTest side (clicks landing on the right row) is in `test_apptest.py`.
"""

from __future__ import annotations

import pytest

from scanpath_studio.ui import dataset_table as dt
from scanpath_studio.ui.dataset_table import DatasetRow


def _row(name: str, order: int, **kwargs) -> DatasetRow:
    return DatasetRow(token=name, name=name, order=order, **kwargs)


class TestCells:
    def test_counts_are_grouped(self):
        row = _row("OneStop", 0, source="published", counts={"Fixations": 2400788})
        assert row.cell("Fixations") == "2,400,788"

    def test_a_measured_zero_is_shown_as_zero(self):
        row = _row("Empty", 0, source="loaded", counts={"Participants": 0})
        assert row.value("Participants") == 0
        assert row.cell("Participants") == "0"
        assert row.gap("Participants") == ""

    def test_never_opened_and_publishing_nothing_is_not_loaded(self):
        row = _row("A local corpus", 0)
        assert {row.cell(f) for f in dt.DATASET_COUNT_FIELDS} == {dt.NOT_LOADED}

    def test_a_figure_the_corpus_does_not_publish_is_not_reported(self):
        row = _row("PoTeC", 0, source="published", counts={"Participants": 75})
        assert row.cell("Participants") == "75"
        assert row.cell("Screens") == dt.NOT_REPORTED

    def test_an_absent_table_is_not_applicable_once_loaded(self):
        row = _row("Demo", 0, source="loaded", counts={"Participants": 3})
        for field in ("Screens", "Words", "Fixations", "Gaze points"):
            assert row.cell(field) == dt.NOT_APPLICABLE
        # The explanation names the reason for *that* field.
        assert "raw-gaze" in row.gap_explanation("Gaze points")
        assert "single screen" in row.gap_explanation("Screens")

    def test_a_count_the_load_could_not_determine_is_unknown(self):
        row = _row("Odd", 0, source="loaded", counts={"Trials": 5})
        assert row.cell("Participants") == dt.UNKNOWN

    def test_counted_but_empty_is_unknown_not_not_loaded(self):
        row = _row("Odd", 0, measured=True)
        assert row.cell("Texts") == dt.UNKNOWN

    @pytest.mark.parametrize("field", dt.DATASET_COUNT_FIELDS)
    def test_no_cell_is_ever_python_none_or_nan(self, field):
        for row in (
            _row("a", 0),
            _row("b", 0, source="loaded", counts=dict.fromkeys([field])),
            _row("c", 0, source="published", counts={}),
        ):
            assert row.cell(field) not in {"", "None", "nan", "NaN", "0"}

    def test_every_gap_label_is_explained(self):
        for label in (dt.NOT_LOADED, dt.NOT_REPORTED, dt.NOT_APPLICABLE, dt.UNKNOWN):
            assert dt.GAP_EXPLANATIONS[label]


class TestStatus:
    """Status says whether a dataset can be opened, never where its
    numbers came from."""

    @pytest.mark.parametrize("source", ["loaded", "published", ""])
    def test_a_row_with_nothing_missing_is_available_whatever_its_counts(self, source):
        assert _row("x", 0, source=source).status_label == dt.AVAILABLE

    def test_a_row_this_session_read_is_loaded(self):
        assert _row("x", 0, loaded=True).status_label == dt.LOADED

    def test_missing_files_win_over_loaded(self):
        row = _row("x", 0, loaded=True, status=dt.NEEDS_SETUP)
        assert row.status_label == dt.NEEDS_SETUP

    def test_a_missing_state_takes_its_place(self):
        row = _row("PoTeC", 0, source="loaded", status=dt.NOT_DOWNLOADED)
        assert row.status_label == dt.NOT_DOWNLOADED

    def test_opening_a_row_does_not_change_what_it_says(self):
        from dataclasses import replace

        row = _row("OneStop", 0, source="loaded", status=dt.NOT_DOWNLOADED)
        assert replace(row, active=True).status_label == row.status_label

    def test_every_status_is_explained(self):
        for label in (
            dt.LOADED,
            dt.AVAILABLE,
            dt.NOT_DOWNLOADED,
            dt.OPENS_IN_DESKTOP,
            dt.NEEDS_SETUP,
        ):
            assert dt.STATUS_EXPLANATIONS[label]
        assert dt.COUNTS_EXPLANATION

    def test_a_dataset_not_fetched_yet_is_a_state_not_a_warning(self):
        """Not downloaded and Opens in the desktop app are said neutrally;
        only files expected and not found keep the warning."""
        assert {dt.NOT_DOWNLOADED, dt.OPENS_IN_DESKTOP} == dt.NEUTRAL_STATUSES
        assert dt.NEEDS_SETUP not in dt.NEUTRAL_STATUSES


class TestCatalogue:
    """A corpus published as several datasets is one entry; every other public
    dataset is one of its own."""

    REGISTRY = {
        "Solo — A corpus": dict(
            short="Solo",
            language="German",
            published_counts={"Participants": 10, "Trials": 40},
            license="CC BY 4.0",
            monitor=(1680, 1050),
        ),
        "Multi — First": dict(
            family="multi",
            variant="First",
            monitor=(2560, 1440),
            published_counts={"Participants": 5, "Trials": 30, "Fixations": 900},
        ),
        "Multi — Second": dict(
            family="multi",
            variant="Second",
            monitor=(2560, 1440),
            published_counts={"Participants": 5, "Trials": 12, "Fixations": 100},
        ),
    }
    FAMILIES = {
        "multi": dict(
            name="Multi corpus",
            short="Multi",
            variant_kind="condition",
            published_counts={"Participants": 10},
        )
    }

    def test_each_corpus_is_one_entry_in_registry_order(self):
        entries = dt.catalogue_entries(self.REGISTRY, self.FAMILIES)
        assert [e.short for e in entries] == ["Solo", "Multi"]
        solo, multi = entries
        assert solo.token == "Solo — A corpus"
        assert solo.members == ("Solo — A corpus",)
        assert multi.token == dt.corpus_row_token("multi")
        assert multi.members == ("Multi — First", "Multi — Second")
        assert multi.variants == ("First", "Second")
        assert multi.variant_labels == {
            "Multi — First": "First",
            "Multi — Second": "Second",
        }
        assert solo.variant_labels == {}

    def test_a_corpus_adds_up_its_variants_readings_but_not_its_readers(self):
        multi = dt.catalogue_entries(self.REGISTRY, self.FAMILIES)[1]
        # 30 + 12 trials and 900 + 100 fixations; readers as the corpus says.
        assert dict(multi.counts) == {
            "Participants": 10,
            "Trials": 42,
            "Fixations": 1000,
        }

    def test_a_corpus_screen_is_its_variants_shared_one(self):
        solo, multi = dt.catalogue_entries(self.REGISTRY, self.FAMILIES)
        assert solo.screen == (1680, 1050)
        assert multi.screen == (2560, 1440)
        registry = {
            **self.REGISTRY,
            "Multi — Second": {**self.REGISTRY["Multi — Second"], "monitor": None},
        }
        multi = dt.catalogue_entries(registry, self.FAMILIES)[1]
        assert (multi.screen, multi.screens_differ) == (None, False)

    def test_a_corpus_of_several_screens_says_they_differ(self):
        registry = {
            **self.REGISTRY,
            "Multi — Second": {
                **self.REGISTRY["Multi — Second"],
                "monitor": (1600, 1024),
            },
        }
        multi = dt.catalogue_entries(registry, self.FAMILIES)[1]
        assert (multi.screen, multi.screens_differ) == (None, True)

    def test_a_corpus_row_token_is_never_a_dataset_name(self):
        """A dataset name is typed text; the row's NUL prefix is not."""
        assert dt.corpus_row_token("multi").startswith("\x00")


class TestSorting:
    @pytest.fixture
    def rows(self):
        return [
            _row("Demo", 0, kind="Sample", source="loaded", counts={"Trials": 36}),
            _row("Sample", 1, kind="Hand-drawn"),
            _row("PoTeC", 2, kind="Public", source="published", counts={"Trials": 900}),
            _row(
                "OneStop",
                3,
                kind="Public",
                source="published",
                counts={"Trials": 24046},
            ),
            _row("mine", 4, kind="Private", source="loaded", counts={"Trials": 9}),
        ]

    def test_unsorted_is_the_offered_order(self, rows):
        assert [r.name for r in dt.sort_rows(reversed(rows), None)] == [
            "Demo",
            "Sample",
            "PoTeC",
            "OneStop",
            "mine",
        ]

    def test_counts_sort_numerically_not_lexically(self, rows):
        # Lexically "9" > "900" > "36" > "24046"; numerically it is the reverse.
        ordered = dt.sort_rows(rows, "Trials", descending=True)
        assert [r.name for r in ordered] == [
            "OneStop",
            "PoTeC",
            "Demo",
            "mine",
            "Sample",
        ]

    def test_missing_values_sort_last_in_both_directions(self, rows):
        assert dt.sort_rows(rows, "Trials")[-1].name == "Sample"
        assert dt.sort_rows(rows, "Trials", descending=True)[-1].name == "Sample"

    def test_names_sort_case_insensitively(self, rows):
        assert [r.name for r in dt.sort_rows(rows, "Dataset")] == [
            "Demo",
            "mine",
            "OneStop",
            "PoTeC",
            "Sample",
        ]

    def test_kind_sorts_by_what_a_row_is(self, rows):
        kinds = [r.kind for r in dt.sort_rows(rows, "Kind")]
        assert kinds == ["Sample", "Hand-drawn", "Private", "Public", "Public"]

    def test_the_open_dataset_does_not_move_the_list(self, rows):
        from dataclasses import replace

        before = [r.name for r in dt.sort_rows(rows, None)]
        opened = [replace(r, active=r.name == "OneStop") for r in rows]
        assert [r.name for r in dt.sort_rows(opened, None)] == before

    def test_status_sorts_as_text(self, rows):
        ordered = [r.status_label for r in dt.sort_rows(rows, "Status")]
        assert ordered == sorted(ordered, key=str.casefold)

    def test_a_header_click_cycles_through_both_directions_then_off(self):
        state = dt.next_sort(None, "Trials")
        assert state == ("Trials", True)  # a count starts largest first
        state = dt.next_sort(state, "Trials")
        assert state == ("Trials", False)
        assert dt.next_sort(state, "Trials") is None
        # A text column starts A → Z, and another column starts over.
        assert dt.next_sort(("Trials", True), "Dataset") == ("Dataset", False)


class TestFiltering:
    @pytest.fixture
    def rows(self):
        return [
            _row("PoTeC", 0, kind="Public", language="German"),
            _row("OneStop", 1, kind="Public", language="English (L1)"),
            _row("My study", 2, kind="Private", language=""),
        ]

    def test_nothing_picked_keeps_everything(self, rows):
        assert dt.filter_rows(rows) == rows

    def test_search_is_a_case_insensitive_substring(self, rows):
        assert [r.name for r in dt.filter_rows(rows, query="stud")] == ["My study"]

    def test_kind_narrows(self, rows):
        picked = dt.filter_rows(rows, kinds=["Public"])
        assert picked and {r.kind for r in picked} == {"Public"}

    def test_a_corpus_row_is_found_by_its_variants(self):
        corpus = _row(
            "OneStop", 0, search_names=("Ordinary reading", "Information seeking")
        )
        other = _row("PoTeC", 1)
        for query in ("ordinary", "Information seeking", "onestop"):
            assert dt.filter_rows([corpus, other], query=query) == [corpus]


def test_the_record_keeps_values_and_cells_apart():
    record = dt.row_record(
        _row("PoTeC", 0, source="published", counts={"Participants": 75})
    )
    assert record["Participants"] == 75
    assert record["Screens"] is None
    assert record["_cells"]["Participants"] == "75"
    assert record["_cells"]["Screens"] == dt.NOT_REPORTED
    assert record["Counts"] == "Published"
    assert record["Status"] == dt.AVAILABLE


@pytest.mark.parametrize(
    ("row", "field"),
    [
        (_row("Demo", 0, source="loaded", counts={"Participants": 3}), "Fixations"),
        (_row("PoTeC", 0, source="published", counts={"Participants": 75}), "Screens"),
    ],
)
def test_a_blank_count_cell_says_why_on_hover(row, field):
    """The table's cell for a count it has no number for carries the reason
    for that field as its hover title, quoted for the attribute."""
    import html

    from scanpath_studio.ui.app import _dataset_count_cell_html

    cell = _dataset_count_cell_html(row, field)
    assert f'title="{html.escape(row.gap_explanation(field), quote=True)}"' in cell
    assert html.escape(row.gap(field)) in cell
    assert "title=" not in _dataset_count_cell_html(row, "Participants")


def test_only_the_blank_count_s_word_takes_the_pointer():
    """The row opens on a click through its cells; the reason's word alone
    takes the pointer for its title, and on a touch screen not even that."""
    from scanpath_studio.ui.styles import get_app_css

    css = " ".join(get_app_css().split())
    assert ".sps-ds-why { pointer-events: auto; cursor: help; }" in css
    assert "@media (hover: none) { .sps-ds-why { pointer-events: none;" in css
    assert ".sps-ds-gap { opacity: 0.6; font-size: 0.85rem; }" in css


class TestOnDisk:
    def test_it_sorts_on_the_bytes_with_the_gaps_last(self):
        rows = [
            _row("Small", 0, disk_bytes=900),
            _row("None", 1),
            _row("Large", 2, disk_bytes=5_000_000),
        ]
        assert dt.next_sort(None, dt.ON_DISK) == (dt.ON_DISK, True)
        ordered = dt.sort_rows(rows, dt.ON_DISK, descending=True)
        assert [row.name for row in ordered] == ["Large", "Small", "None"]
        ordered = dt.sort_rows(rows, dt.ON_DISK)
        assert [row.name for row in ordered] == ["Small", "Large", "None"]

    @pytest.mark.parametrize(
        ("row", "why"),
        [
            (_row("P", 0, kind="Public", status=dt.NOT_DOWNLOADED), "not on this"),
            (_row("P", 0, kind="Public"), "Not measured"),
            (_row("M", 0, kind="Private", added=True), "Not saved"),
        ],
    )
    def test_a_row_without_a_size_says_why(self, row, why):
        assert why in row.disk_gap_explanation
