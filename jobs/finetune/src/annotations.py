"""Prepare and validate human-reviewed scoring labels for M10 fine-tuning."""

import argparse
import json
from pathlib import Path
from typing import Any

import yaml

from shared.schemas import DimensionName, EvidenceItem, IdeaCard, ScoreRequest

DIMENSIONS = [item.value for item in DimensionName]


def _read_cards(path: Path) -> list[IdeaCard]:
    return [
        IdeaCard.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def create_review_queue(cards_path: Path, output_path: Path, idea_count: int = 10) -> int:
    """Create six human-scoring rows per distinct idea; labels are always blank."""
    cards = _read_cards(cards_path)
    if len(cards) < idea_count:
        raise ValueError(f"Need {idea_count} cards; found {len(cards)}")
    # Stable, source-balanced selection makes queue generation repeatable.
    grouped: dict[str, list[IdeaCard]] = {}
    for card in cards:
        grouped.setdefault(card.source, []).append(card)
    selected: list[IdeaCard] = []
    source_names = sorted(grouped)
    while len(selected) < idea_count and any(grouped.values()):
        for source in source_names:
            if grouped[source] and len(selected) < idea_count:
                selected.append(grouped[source].pop(0))

    rows = review_rows_for_cards(selected)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    return len(rows)


def review_rows_for_cards(cards: list[IdeaCard]) -> list[dict[str, Any]]:
    """Build blank human label rows for already-selected idea cards."""
    rows: list[dict[str, Any]] = []
    for card in cards:
        evidence_id = f"{card.id}#c0"
        evidence = EvidenceItem(
            evidence_id=evidence_id,
            card_id=card.id,
            quote=card.text[:700] or card.summary,
            source=card.source,
            url=card.url,
            retrieved_at=str(card.fetched_at),
        )
        for dimension in DIMENSIONS:
            rubric_path = Path("rubrics") / f"{dimension}.yaml"
            rubric = yaml.safe_load(rubric_path.read_text(encoding="utf-8"))
            req = ScoreRequest(
                dimension=DimensionName(dimension),
                rubric_version=f"{dimension}@v1",
                rubric_text=json.dumps(rubric, ensure_ascii=False),
                idea_text=f"{card.name}: {card.summary}\nProblem: {card.problem}",
                evidence=[evidence],
                features={},
            )
            rows.append(
                {
                    "label_id": f"{card.id}:{dimension}",
                    "idea_id": f"ft_{card.id}",
                    "dimension": dimension,
                    "score_request": req.model_dump(mode="json"),
                    "gold": None,
                    "checked_by_human": False,
                    "reviewed_by": "",
                    "reviewed_at": "",
                }
            )

    return rows


def validate_reviewed_labels(path: Path, minimum: int = 60) -> list[dict[str, Any]]:
    """Reject machine drafts and invalid/ungrounded rows before training or evaluation."""
    rows = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    if len(rows) < minimum:
        raise ValueError(f"Need at least {minimum} reviewed rows; found {len(rows)}")
    seen: set[tuple[str, str]] = set()
    for index, row in enumerate(rows, start=1):
        label_key = (str(row.get("idea_id", "")), str(row.get("dimension", "")))
        if label_key in seen:
            raise ValueError(f"Duplicate idea/dimension at row {index}: {label_key}")
        seen.add(label_key)
        if row.get("checked_by_human") is not True or not str(row.get("reviewed_by", "")).strip():
            raise ValueError(f"Row {index} is not marked as human-reviewed with reviewer identity")
        if row.get("dimension") not in DIMENSIONS:
            raise ValueError(f"Row {index} has an unknown dimension")
        gold = row.get("gold")
        if not isinstance(gold, dict):
            raise ValueError(f"Row {index} has no human gold label")
        score = float(gold.get("score", -1))
        confidence = float(gold.get("confidence", -1))
        reason = str(gold.get("reason", "")).strip()
        evidence_ids = {item["evidence_id"] for item in row["score_request"]["evidence"]}
        cited_ids = set(gold.get("evidence_ids", []))
        if not 0 <= score <= 5 or not 0 <= confidence <= 1 or not reason:
            raise ValueError(f"Row {index} has an invalid score, confidence, or reason")
        if not cited_ids or not cited_ids.issubset(evidence_ids):
            raise ValueError(f"Row {index} must cite at least one supplied evidence id")
    if set(DIMENSIONS) - {row["dimension"] for row in rows}:
        raise ValueError("Reviewed set must cover all six scoring dimensions")
    if len({row["idea_id"] for row in rows}) < 10:
        raise ValueError("Reviewed set must cover at least 10 distinct ideas")
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or validate scoring annotation data")
    parser.add_argument("--cards", default="data/snapshot/cards.jsonl")
    parser.add_argument("--queue", default="jobs/finetune/data/annotation_queue.jsonl")
    parser.add_argument("--validate", default="")
    args = parser.parse_args()
    if args.validate:
        rows = validate_reviewed_labels(Path(args.validate))
        print(
            json.dumps({"reviewed_examples": len(rows), "ideas": len({r["idea_id"] for r in rows})})
        )
    else:
        print(
            json.dumps({"annotation_rows": create_review_queue(Path(args.cards), Path(args.queue))})
        )


if __name__ == "__main__":
    main()
