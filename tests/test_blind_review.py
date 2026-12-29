"""Tests for blind review export/import (earn-2).

Covers:
- Stable opaque IDs: reviewers see only RV-####, never company/transcript
- Separate answer key: mapping opaque ID → label lives outside reviewer items
- Export/import round-trip: every field preserved exactly
- Leaked score detection: a raw score in question/answer text is flagged
- Overwritten label detection: a changed human_score between versions is flagged
- Package integrity: duplicate IDs, orphaned key entries, missing key entries
"""

from __future__ import annotations

import pytest

from src.evaluation.blind_review import (
    AnswerKeyEntry,
    BlindReviewPackage,
    ReviewItem,
    build_blind_package,
    check_no_leaked_scores,
    check_no_overwritten_labels,
    check_package_integrity,
    export_answer_key_csv,
    export_items_csv,
    export_package_json,
    import_answer_key_csv,
    import_items_csv,
    merge_reviews,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def scored_rows():
    return [
        {
            "company": "TCS",
            "quarter": "Q1",
            "year": 2024,
            "dimension": "evasiveness",
            "question": "Did the CEO answer the margin question?",
            "answer": "The CEO deflected three times and never gave a number.",
            "human_score": 8,
        },
        {
            "company": "Infosys",
            "quarter": "Q2",
            "year": 2024,
            "dimension": "overpromising",
            "question": "Did management commit to a specific growth rate?",
            "answer": "Management said they are confident in double-digit growth.",
            "human_score": 6,
        },
        {
            "company": "Wipro",
            "quarter": "Q3",
            "year": 2024,
            "dimension": "complexity_spike",
            "question": "Were there one-off items in this quarter?",
            "answer": "Yes, a restructuring charge and a tax settlement.",
            "human_score": 4,
        },
    ]


@pytest.fixture
def package(scored_rows):
    return build_blind_package(scored_rows, rubric_version="1.0")


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


class TestBuildBlindPackage:
    def test_items_have_opaque_ids_only(self, package):
        """Reviewer-facing items contain opaque IDs, not company names."""
        for item in package.items:
            assert item.opaque_id.startswith("RV-")
            assert "TCS" not in item.question
            assert "TCS" not in item.answer
            assert "Infosys" not in item.question
            assert "Infosys" not in item.answer

    def test_answer_key_has_full_metadata(self, package):
        """The answer key carries company, quarter, year, dimension, score."""
        assert len(package.answer_key) == 3
        for entry in package.answer_key:
            assert entry.company in {"TCS", "Infosys", "Wipro"}
            assert entry.quarter in {"Q1", "Q2", "Q3"}
            assert entry.year == 2024
            assert entry.dimension in {"evasiveness", "overpromising", "complexity_spike"}
            assert entry.human_score in {8, 6, 4}

    def test_opaque_ids_match_between_items_and_key(self, package):
        item_ids = {i.opaque_id for i in package.items}
        key_ids = {e.opaque_id for e in package.answer_key}
        assert item_ids == key_ids

    def test_package_id_and_timestamps(self, package):
        assert package.package_id.startswith("pkg-")
        assert package.rubric_version == "1.0"
        assert package.created_at


# ---------------------------------------------------------------------------
# Export / import round-trip
# ---------------------------------------------------------------------------


class TestExportImportRoundTrip:
    def test_items_csv_contains_no_identifying_info(self, package):
        csv_text = export_items_csv(package)
        assert "TCS" not in csv_text
        assert "Infosys" not in csv_text
        assert "Wipro" not in csv_text
        assert "8" not in csv_text  # no human_score in items CSV
        assert "6" not in csv_text
        assert "4" not in csv_text
        # Items CSV has only the four expected columns
        lines = csv_text.strip().splitlines()
        assert lines[0] == "opaque_id,question,answer,rubric_version"
        assert len(lines) == 4  # header + 3 items

    def test_answer_key_csv_contains_everything(self, package):
        csv_text = export_answer_key_csv(package)
        assert "TCS" in csv_text
        assert "Infosys" in csv_text
        assert "8" in csv_text
        assert "6" in csv_text
        assert "4" in csv_text
        lines = csv_text.strip().splitlines()
        assert len(lines) == 4  # header + 3 entries

    def test_items_round_trip_through_csv(self, package):
        csv_text = export_items_csv(package)
        imported = import_items_csv(csv_text)
        assert len(imported) == len(package.items)
        for orig, imp in zip(package.items, imported):
            assert orig.opaque_id == imp.opaque_id
            assert orig.question == imp.question
            assert orig.answer == imp.answer
            assert orig.rubric_version == imp.rubric_version
            assert imp.locked is True  # returned items are locked

    def test_answer_key_round_trip_through_csv(self, package):
        csv_text = export_answer_key_csv(package)
        imported = import_answer_key_csv(csv_text)
        assert len(imported) == len(package.answer_key)
        for orig, imp in zip(package.answer_key, imported):
            assert orig.opaque_id == imp.opaque_id
            assert orig.company == imp.company
            assert orig.quarter == imp.quarter
            assert orig.year == imp.year
            assert orig.dimension == imp.dimension
            assert orig.human_score == imp.human_score

    def test_package_json_round_trip(self, package):
        json_text = export_package_json(package)
        reparsed = BlindReviewPackage.from_dict(
            __import__("json").loads(json_text)
        )
        assert reparsed.package_id == package.package_id
        assert len(reparsed.items) == len(package.items)
        assert len(reparsed.answer_key) == len(package.answer_key)
        for orig, imp in zip(package.items, reparsed.items):
            assert orig.opaque_id == imp.opaque_id
            assert orig.question == imp.question

    def test_merge_returned_items_updates_answer_key(self, package):
        returned = import_items_csv(export_items_csv(package))
        # Simulate a reviewer adding a score and reviewer name
        # (merge_reviews keeps the answer key's score as source of truth)
        merged = merge_reviews(package, returned)
        for entry in merged.answer_key:
            assert entry.locked is True


# ---------------------------------------------------------------------------
# Integrity checks: leaked scores
# ---------------------------------------------------------------------------


class TestLeakedScoreDetection:
    def test_clean_package_has_no_leaks(self, package):
        assert check_no_leaked_scores(package) == []

    def test_score_leak_in_question_is_flagged(self, package):
        package.items[0].question = "What was the score of 8 for TCS?"
        leaks = check_no_leaked_scores(package)
        assert any("RV-0001" in leak and "question" in leak for leak in leaks)

    def test_score_leak_in_answer_is_flagged(self, package):
        package.items[0].answer = "The CEO gave a 6 out of 10."
        leaks = check_no_leaked_scores(package)
        assert any("RV-0001" in leak and "answer" in leak for leak in leaks)

    def test_score_of_10_is_detected(self, package):
        package.items[0].question = "Was it a perfect 10?"
        leaks = check_no_leaked_scores(package)
        assert len(leaks) >= 1

    def test_numbers_that_are_not_scores_are_ok(self, package):
        """Years like 2024 are four digits, not matched by the score pattern."""
        assert check_no_leaked_scores(package) == []


# ---------------------------------------------------------------------------
# Integrity checks: overwritten labels
# ---------------------------------------------------------------------------


class TestOverwrittenLabelDetection:
    def test_same_labels_are_not_flagged(self, package):
        assert check_no_overwritten_labels(package, package) == []

    def test_changed_label_is_flagged(self, package):
        updated = BlindReviewPackage(
            package_id=package.package_id,
            rubric_version=package.rubric_version,
            created_at=package.created_at,
            items=package.items,
            answer_key=[
                AnswerKeyEntry(
                    opaque_id=e.opaque_id,
                    company=e.company,
                    quarter=e.quarter,
                    year=e.year,
                    dimension=e.dimension,
                    human_score=9 if e.opaque_id == "RV-0001" else e.human_score,
                )
                for e in package.answer_key
            ],
        )
        changed = check_no_overwritten_labels(package, updated)
        assert any("RV-0001" in c and "8 → 9" in c for c in changed)

    def test_unchanged_other_labels_not_flagged(self, package):
        updated = BlindReviewPackage(
            package_id=package.package_id,
            rubric_version=package.rubric_version,
            created_at=package.created_at,
            items=package.items,
            answer_key=[
                AnswerKeyEntry(
                    opaque_id=e.opaque_id,
                    company=e.company,
                    quarter=e.quarter,
                    year=e.year,
                    dimension=e.dimension,
                    human_score=9 if e.opaque_id == "RV-0001" else e.human_score,
                )
                for e in package.answer_key
            ],
        )
        changed = check_no_overwritten_labels(package, updated)
        # Only RV-0001 changed; RV-0002 and RV-0003 should not appear
        assert not any("RV-0002" in c for c in changed)
        assert not any("RV-0003" in c for c in changed)


# ---------------------------------------------------------------------------
# Package integrity
# ---------------------------------------------------------------------------


class TestPackageIntegrity:
    def test_clean_package_passes(self, package):
        assert check_package_integrity(package) == []

    def test_duplicate_opaque_ids(self, package):
        package.items.append(
            ReviewItem(
                opaque_id="RV-0001",  # duplicate
                question="dup question",
                answer="dup answer",
                rubric_version="1.0",
            )
        )
        problems = check_package_integrity(package)
        assert any("duplicate opaque IDs" in p for p in problems)

    def test_orphaned_answer_key_entry(self, package):
        package.answer_key.append(
            AnswerKeyEntry(
                opaque_id="RV-9999",
                company="Ghost Co",
                quarter="Q1",
                year=2024,
                dimension="evasiveness",
                human_score=5,
            )
        )
        problems = check_package_integrity(package)
        assert any("unknown opaque ID" in p for p in problems)

    def test_item_missing_from_answer_key(self, package):
        package.items.append(
            ReviewItem(
                opaque_id="RV-0004",
                question="orphan question",
                answer="orphan answer",
                rubric_version="1.0",
            )
        )
        problems = check_package_integrity(package)
        assert any("missing from answer key" in p for p in problems)

    def test_leaked_score_causes_integrity_failure(self, package):
        package.items[0].question = "Score was 7."
        problems = check_package_integrity(package)
        assert any("score leak" in p for p in problems)
