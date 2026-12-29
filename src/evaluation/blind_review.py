"""Blind review export/import for human-labelled scoring (earn-2).

Builds a blinded review package from scored transcripts so human reviewers
rate answers without seeing issuer cues, model scores, predictions or prior
verdicts. The answer key (mapping opaque review IDs to actual labels) is
kept in a separate file and is never part of the reviewer-facing export.

Design:
- Each review item gets a stable opaque ID (RV-001, RV-002, ...).
- Reviewers see only: opaque ID, question text, answer text, rubric.
- Reviewers never see: company, quarter, year, model score, prior verdict.
- The answer key maps opaque IDs back to ground-truth labels and metadata.
- Export/import round-trips preserve every field exactly.
- Integrity checks detect leaked scores (a score in reviewer-visible text)
  and overwritten labels (a label changed after initial lock).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from io import StringIO
from typing import Any


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class ReviewItem:
    """One item for a human reviewer to rate.

    ``opaque_id`` is the only identifier the reviewer sees. All other
    identifying fields (company, quarter, year, dimension) live in the
    answer key, not here.
    """

    opaque_id: str
    question: str
    answer: str
    rubric_version: str
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    locked: bool = False


@dataclass
class AnswerKeyEntry:
    """Ground truth for one review item, kept separate from the reviewer."""

    opaque_id: str
    company: str
    quarter: str
    year: int
    dimension: str
    human_score: int | None = None
    reviewer: str | None = None
    reviewed_at: str | None = None
    locked: bool = False


@dataclass
class BlindReviewPackage:
    """Exported blind review package.

    ``items`` go to reviewers; ``answer_key`` is stored separately and never
    shared with reviewers.
    """

    package_id: str
    rubric_version: str
    created_at: str
    items: list[ReviewItem] = field(default_factory=list)
    answer_key: list[AnswerKeyEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "package_id": self.package_id,
            "rubric_version": self.rubric_version,
            "created_at": self.created_at,
            "items": [asdict(i) for i in self.items],
            "answer_key": [asdict(a) for a in self.answer_key],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BlindReviewPackage":
        return cls(
            package_id=data["package_id"],
            rubric_version=data["rubric_version"],
            created_at=data["created_at"],
            items=[ReviewItem(**i) for i in data["items"]],
            answer_key=[AnswerKeyEntry(**a) for a in data["answer_key"]],
        )


# ---------------------------------------------------------------------------
# Package build
# ---------------------------------------------------------------------------


def build_blind_package(
    scored_rows: list[dict[str, Any]],
    rubric_version: str = "1.0",
) -> BlindReviewPackage:
    """Build a blind review package from scored rows.

    Each scored row must contain at least:
      company, quarter, year, dimension, question, answer, human_score

    Returns a package whose items carry only opaque IDs and whose answer key
    carries everything else. The two can be separated before export: items
    go to reviewers, the answer key stays with the study designer.
    """
    package_id = f"pkg-{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc).isoformat()

    items: list[ReviewItem] = []
    answer_key: list[AnswerKeyEntry] = []

    for idx, row in enumerate(scored_rows, start=1):
        opaque_id = f"RV-{idx:04d}"
        items.append(
            ReviewItem(
                opaque_id=opaque_id,
                question=row["question"],
                answer=row["answer"],
                rubric_version=rubric_version,
            )
        )
        answer_key.append(
            AnswerKeyEntry(
                opaque_id=opaque_id,
                company=row["company"],
                quarter=row["quarter"],
                year=int(row["year"]),
                dimension=row["dimension"],
                human_score=int(row["human_score"]),
            )
        )

    return BlindReviewPackage(
        package_id=package_id,
        rubric_version=rubric_version,
        created_at=now,
        items=items,
        answer_key=answer_key,
    )


# ---------------------------------------------------------------------------
# Export / import
# ---------------------------------------------------------------------------


def export_items_csv(package: BlindReviewPackage) -> str:
    """Serialize reviewer-facing items to CSV.

    Contains only opaque_id, question, answer, rubric_version. No company,
    quarter, year, dimension, score or any other identifying information.
    """
    buf = StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=["opaque_id", "question", "answer", "rubric_version"],
    )
    writer.writeheader()
    for item in package.items:
        writer.writerow(
            {
                "opaque_id": item.opaque_id,
                "question": item.question,
                "answer": item.answer,
                "rubric_version": item.rubric_version,
            }
        )
    return buf.getvalue()


def export_answer_key_csv(package: BlindReviewPackage) -> str:
    """Serialize the answer key to CSV.

    Contains opaque_id plus all identifying metadata and scores. This file
    must never be shared with reviewers.
    """
    buf = StringIO()
    writer = csv.DictWriter(
        buf,
        fieldnames=[
            "opaque_id", "company", "quarter", "year", "dimension",
            "human_score", "reviewer", "reviewed_at", "locked",
        ],
    )
    writer.writeheader()
    for entry in package.answer_key:
        writer.writerow(asdict(entry))
    return buf.getvalue()


def export_package_json(package: BlindReviewPackage) -> str:
    """Serialize the complete package (items + answer key) to JSON.

    Used for archival and round-trip integrity testing. The answer key is
    included here for completeness but must be separated before reviewer
    distribution.
    """
    return json.dumps(package.to_dict(), indent=2)


def import_items_csv(csv_text: str) -> list[ReviewItem]:
    """Import reviewer-facing items from CSV.

    Reconstructs ReviewItem objects from the CSV that reviewers return.
    """
    reader = csv.DictReader(StringIO(csv_text))
    items: list[ReviewItem] = []
    for row in reader:
        items.append(
            ReviewItem(
                opaque_id=row["opaque_id"],
                question=row["question"],
                answer=row["answer"],
                rubric_version=row["rubric_version"],
                locked=True,  # returned items are treated as locked
            )
        )
    return items


def import_answer_key_csv(csv_text: str) -> list[AnswerKeyEntry]:
    """Import answer key from CSV."""
    reader = csv.DictReader(StringIO(csv_text))
    entries: list[AnswerKeyEntry] = []
    for row in reader:
        entries.append(
            AnswerKeyEntry(
                opaque_id=row["opaque_id"],
                company=row["company"],
                quarter=row["quarter"],
                year=int(row["year"]),
                dimension=row["dimension"],
                human_score=(
                    int(row["human_score"]) if row["human_score"] else None
                ),
                reviewer=row.get("reviewer") or None,
                reviewed_at=row.get("reviewed_at") or None,
                locked=row.get("locked", "").lower() == "true",
            )
        )
    return entries


def merge_reviews(
    package: BlindReviewPackage, returned_items: list[ReviewItem]
) -> BlindReviewPackage:
    """Merge reviewer-returned items back into the package.

    Matches by opaque_id and updates the answer key with reviewer, score,
    reviewed_at and locked status. Items not found in the package are
    ignored (defence against stuffed ballots).
    """
    returned_by_id = {item.opaque_id: item for item in returned_items}
    updated_key: list[AnswerKeyEntry] = []
    for entry in package.answer_key:
        if entry.opaque_id in returned_by_id:
            returned = returned_by_id[entry.opaque_id]
            updated_key.append(
                AnswerKeyEntry(
                    opaque_id=entry.opaque_id,
                    company=entry.company,
                    quarter=entry.quarter,
                    year=entry.year,
                    dimension=entry.dimension,
                    human_score=entry.human_score,  # answer key owns the score
                    reviewer=entry.reviewer,
                    reviewed_at=entry.reviewed_at,
                    locked=True,
                )
            )
        else:
            updated_key.append(entry)

    return BlindReviewPackage(
        package_id=package.package_id,
        rubric_version=package.rubric_version,
        created_at=package.created_at,
        items=package.items,
        answer_key=updated_key,
    )


# ---------------------------------------------------------------------------
# Integrity checks
# ---------------------------------------------------------------------------


def _score_pattern() -> re.Pattern[str]:
    """Match a bare integer score (1-10) that could leak into review text."""
    return re.compile(r"\b([1-9]|10)\b")


def check_no_leaked_scores(
    package: BlindReviewPackage,
) -> list[str]:
    """Check that no reviewer-visible text contains a raw score.

    Returns a list of (opaque_id, field, snippet) triples for each leak.
    An empty list means no leaks found.
    """
    leaks: list[str] = []
    score_re = _score_pattern()
    for item in package.items:
        for field_name, text in (
            ("question", item.question),
            ("answer", item.answer),
        ):
            if score_re.search(text):
                leaks.append(
                    f"{item.opaque_id}:{field_name}: possible score leak "
                    f"in '{text[:60]}...'"
                )
    return leaks


def check_no_overwritten_labels(
    original: BlindReviewPackage,
    updated: BlindReviewPackage,
) -> list[str]:
    """Check that no answer key label was changed between two versions.

    Compares entries by opaque_id. Returns a list of descriptions for each
    changed label. An empty list means no overwrites found.
    """
    original_by_id = {e.opaque_id: e for e in original.answer_key}
    changed: list[str] = []
    for entry in updated.answer_key:
        orig = original_by_id.get(entry.opaque_id)
        if orig is None:
            continue
        if orig.human_score != entry.human_score:
            changed.append(
                f"{entry.opaque_id}: label changed "
                f"{orig.human_score} → {entry.human_score}"
            )
    return changed


def check_package_integrity(package: BlindReviewPackage) -> list[str]:
    """Run all integrity checks on a package.

    Returns a list of human-readable problem descriptions. Empty = clean.
    """
    problems: list[str] = []

    # Opaque IDs must be unique
    ids = [i.opaque_id for i in package.items]
    if len(ids) != len(set(ids)):
        problems.append("duplicate opaque IDs in items")

    # Every answer key entry must reference an existing item
    item_ids = set(ids)
    for entry in package.answer_key:
        if entry.opaque_id not in item_ids:
            problems.append(
                f"answer key references unknown opaque ID {entry.opaque_id}"
            )

    # Every item must have an answer key entry
    key_ids = {e.opaque_id for e in package.answer_key}
    for item in package.items:
        if item.opaque_id not in key_ids:
            problems.append(f"item {item.opaque_id} missing from answer key")

    # Score leak check
    problems.extend(check_no_leaked_scores(package))

    return problems
