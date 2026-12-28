"""Integrity of the computation register.

These guard *catalogue drift*, not correctness: they prove the register still
describes the code that exists, that nothing user-visible has quietly appeared
without an entry, and that its Markdown rendering covers every entry. None of them
claims a computation is right — that is what the per-entry ``status`` field is
for, and why it is conservative.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from scanpath_studio.analysis import computations as reg

REPO = Path(__file__).resolve().parents[1]
#: Every register entry, by its id.
BY_ID = {entry.id: entry for entry in reg.REGISTER}
#: The statuses an entry may claim.
STATUSES = (
    reg.STATUS_VERIFIED,
    reg.STATUS_PARTIAL,
    reg.STATUS_UNVERIFIED,
    reg.STATUS_CONVENTION,
)


class TestSchema:
    def test_ids_are_unique_and_stable_shaped(self):
        ids = [entry.id for entry in reg.REGISTER]
        assert len(ids) == len(set(ids)), "duplicate register id"
        for entry_id in ids:
            assert "." in entry_id, f"{entry_id}: expected a `group.name` id"
            assert entry_id == entry_id.lower()
            assert " " not in entry_id

    def test_every_entry_is_completely_described(self):
        for entry in reg.REGISTER:
            assert entry.name, entry.id
            assert entry.summary.endswith("."), f"{entry.id}: summary is a sentence"
            assert entry.formula, f"{entry.id}: no formula"
            assert entry.category in reg.CATEGORIES, f"{entry.id}: {entry.category}"
            assert entry.status in STATUSES, f"{entry.id}: {entry.status}"
            assert entry.consumers, f"{entry.id}: names no consumer"

    def test_a_verified_entry_names_the_test_that_verifies_it(self):
        """*Verified* is a claim about evidence, so it must point at some."""
        for entry in reg.REGISTER:
            if entry.status == reg.STATUS_VERIFIED:
                assert entry.tests, f"{entry.id} claims Verified with no tests"
                assert entry.tiers, f"{entry.id} claims Verified with no tier"

    @pytest.mark.parametrize("entry", reg.REGISTER, ids=lambda e: e.id)
    def test_the_code_link_resolves(self, entry):
        """Every entry points at a module and symbol that actually exist."""
        module_path = REPO / entry.module
        assert module_path.exists(), f"{entry.id}: no such file {entry.module}"
        if not entry.symbol:
            return
        module_name = entry.module.replace("/", ".").removesuffix(".py")
        module = importlib.import_module(module_name)
        assert hasattr(module, entry.symbol), (
            f"{entry.id}: {module_name} has no {entry.symbol}"
        )

    @pytest.mark.parametrize("entry", reg.REGISTER, ids=lambda e: e.id)
    def test_referenced_tests_exist(self, entry):
        for test_path in entry.tests:
            assert (REPO / test_path).exists(), f"{entry.id}: missing {test_path}"


class TestNothingUserVisibleIsMissing:
    """The catalogue must not fall behind the code it describes."""

    def test_every_canonical_measure_has_an_entry(self):
        from scanpath_studio.analysis.aggregation import MEASURES

        described = " ".join(
            f"{entry.output} {entry.formula} {entry.summary}" for entry in reg.REGISTER
        )
        for key, measure in MEASURES.items():
            assert measure.column in described, (
                f"aggregation.MEASURES['{key}'] → column "
                f"'{measure.column}' appears in no register entry"
            )

    def test_every_drift_correction_algorithm_is_covered(self):
        from scanpath_studio.analysis.alignment import ALGORITHMS

        entry = BY_ID["align.algorithms"]
        for name in ALGORITHMS:
            assert name in entry.formula, f"algorithm '{name}' is not listed"

    def test_the_similarity_metric_is_covered(self):
        assert "sim.nld" in BY_ID
        assert BY_ID["sim.nld"].unit.startswith("dimensionless")

    def test_each_category_is_populated(self):
        """An empty category means a whole class of work goes undescribed."""
        for category in reg.CATEGORIES:
            if category == reg.CATEGORY_IMPORTED:
                continue  # covered by the `precedence` field on each measure
            assert reg.entries_in(category), f"no entries for {category}"


class TestMarkdownRendering:
    def test_every_entry_reaches_the_page(self):
        rendered = reg.to_markdown()
        for entry in reg.REGISTER:
            assert f"`{entry.id}`" in rendered


class TestKnownInconsistenciesAreRecorded:
    """Known discrepancies are recorded, not silently fixed: the affected
    entries carry what changed and why."""

    def test_the_saccade_amplitude_units_finding_is_recorded(self):
        entry = BY_ID["fix.saccade_amplitude"]
        assert entry.unit == "px"
        assert "_deg" in entry.precedence

    def test_the_two_within_word_scales_point_at_one_accessor(self):
        """The letter measures resolve through `word_char_advance` rather than
        deriving their own `width / len(text)`, and the geometry entries have to
        say how the two scales relate — a reader landing on either one must not
        conclude that a tiling box's right edge (the experiment's, including the
        trailing space) is where its letters end."""
        advance = BY_ID["geom.word_char_advance"]
        assert "width / len(text)" in advance.precedence
        for consumer in (
            "measure.landing_position",
            "agg.landing_curve",
        ):
            assert consumer in advance.precedence
            assert "word_char_advance" in BY_ID[consumer].formula
        bounds = BY_ID["geom.word_box_bounds"]
        assert "between" in bounds.precedence
        assert "word_char_advance" in bounds.precedence
        assert "word_glyph_span" in bounds.precedence
        # The page describes the geometry as it is: no half-space shift (7.4%).
        assert "7.4%" not in bounds.precedence


class TestMeasureEntry:
    """The Corpus Analysis measure note quotes the register, not a second list."""

    def test_every_measure_but_recorded_duration_has_its_entry(self):
        from scanpath_studio.analysis.aggregation import MEASURES

        for key, measure in MEASURES.items():
            entry = reg.measure_entry(measure.column)
            if key == "fix_dur":
                assert entry is None  # a recorded value, not a derived one
            else:
                assert entry is not None, key
                assert entry.id.startswith(("measure.", "fix."))

    def test_first_and_total_duration_read_apart(self):
        ffd = reg.measure_entry("first_fixation_duration_ms")
        tfd = reg.measure_entry("total_fixation_duration_ms")
        assert (ffd.id, tfd.id) == ("measure.ffd", "measure.tfd")
        assert ffd.summary != tfd.summary
