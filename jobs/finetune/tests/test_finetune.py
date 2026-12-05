"""Tests for human-label integrity and measured benchmark metric calculation."""

import json
from pathlib import Path

import pytest
from jobs.finetune.src.annotations import create_review_queue, validate_reviewed_labels
from jobs.finetune.src.evaluate_models import _run_model

from shared.schemas import ScoreRequest

ROOT = Path(__file__).resolve().parents[3]


class StaticScorer:
    last_cost_usd = 0.0

    def generate_score_json(self, request: ScoreRequest) -> str:
        return json.dumps(
            {
                "score": 3.0,
                "confidence": 0.8,
                "evidence_ids": [request.evidence[0].evidence_id],
                "reason": "Measured benchmark fixture.",
            }
        )


def test_review_queue_is_blank_and_only_checked_rows_validate(tmp_path: Path) -> None:
    cards = ROOT / "eval" / "retrieval" / "eval_cards.jsonl"
    queue_path = tmp_path / "annotation_queue.jsonl"
    count = create_review_queue(cards, queue_path, idea_count=10)
    assert count == 60
    queue = [json.loads(line) for line in queue_path.read_text(encoding="utf-8").splitlines()]
    assert all(row["checked_by_human"] is False and row["gold"] is None for row in queue)
    with pytest.raises(ValueError, match="human-reviewed"):
        validate_reviewed_labels(queue_path)

    for row in queue:
        row["gold"] = {
            "score": 3.0,
            "confidence": 0.7,
            "evidence_ids": [row["score_request"]["evidence"][0]["evidence_id"]],
            "reason": "Reviewed against the supplied evidence and rubric.",
        }
        row["checked_by_human"] = True
        row["reviewed_by"] = "test annotator"
        row["reviewed_at"] = "2026-12-01T12:00:00Z"
    reviewed_path = tmp_path / "eval_checked.jsonl"
    reviewed_path.write_text("".join(json.dumps(row) + "\n" for row in queue), encoding="utf-8")
    assert len(validate_reviewed_labels(reviewed_path)) == 60


def test_benchmark_metrics_use_backend_predictions() -> None:
    row = {
        "label_id": "idea-a:demand_pain",
        "score_request": {
            "dimension": "demand_pain",
            "rubric_version": "demand_pain@v1",
            "rubric_text": "0 to 5",
            "idea_text": "Test",
            "evidence": [
                {
                    "evidence_id": "card-a#c0",
                    "card_id": "card-a",
                    "quote": "Evidence",
                    "source": "github",
                    "url": "https://example.com/card-a",
                    "retrieved_at": "2026-12-01T00:00:00Z",
                }
            ],
            "features": {},
        },
        "gold": {"score": 3.0, "evidence_ids": ["card-a#c0"]},
    }
    metrics = _run_model([row], StaticScorer(), "fixture")
    assert metrics["mae_valid"] == 0.0
    assert metrics["valid_json_rate"] == 1.0
    assert metrics["real_evidence_rate"] == 1.0
