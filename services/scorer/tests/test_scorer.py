"""Unit and API tests for M10 Scoring Model Server (validation, retry, fallback)."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from services.scorer.src.config import ScorerSettings
from services.scorer.src.main import create_app
from services.scorer.src.model import GeminiHostedBackend
from shared.schemas import DimensionName, EvidenceItem, ScoreRequest

RECORDED_RESPONSES = json.loads(
    (Path(__file__).parent / "fixtures" / "recorded_model_responses.json").read_text(
        encoding="utf-8"
    )
)


class FlakyOnceBackend:
    """Returns invalid JSON once, then valid JSON on retry."""

    def __init__(self) -> None:
        self.calls = 0

    def generate_score_json(self, req: ScoreRequest) -> str:
        self.calls += 1
        if self.calls == 1:
            return str(RECORDED_RESPONSES["invalid_json"])
        return str(RECORDED_RESPONSES["valid_retry_template"]).replace(
            "__EVIDENCE_ID__", req.evidence[0].evidence_id
        )


class AlwaysBrokenBackend:
    """Always outputs invalid schema / hallucinated evidence_ids."""

    def generate_score_json(self, req: ScoreRequest) -> str:
        return str(RECORDED_RESPONSES["hallucinated_evidence"])


class ValidFallbackBackend:
    def generate_score_json(self, req: ScoreRequest) -> str:
        return json.dumps(
            {
                "score": 3.5,
                "confidence": 0.8,
                "evidence_ids": [req.evidence[0].evidence_id],
                "reason": "Hosted fallback fixture grounded in supplied evidence.",
            }
        )


def _sample_req(with_evidence: bool = True) -> ScoreRequest:
    ev = (
        [
            EvidenceItem(
                evidence_id="card_1#c0",
                card_id="card_1",
                quote="Users complain about manual CSV exports",
                source="hackernews",
                url="https://news.ycombinator.com/item?id=1",
                retrieved_at="2026-11-28T00:00:00Z",
            )
        ]
        if with_evidence
        else []
    )
    return ScoreRequest(
        dimension=DimensionName.DEMAND_PAIN,
        rubric_version="demand_pain@v1",
        rubric_text="0..5 scale",
        idea_text="Automated CSV exporter",
        evidence=ev,
        features={"n_sources": 4, "trend_growth": 0.2},
    )


def test_scorer_retries_once_and_succeeds() -> None:
    flaky = FlakyOnceBackend()
    client = TestClient(create_app(ScorerSettings(), primary_backend=flaky))
    resp = client.post("/score", json=_sample_req().model_dump(mode="json"))
    assert resp.status_code == 200
    assert resp.json()["score"] == 4.0
    assert flaky.calls == 2
    assert client.get("/metrics").json()["retries_total"] == 1
    assert client.get("/metrics").json()["fallbacks_total"] == 0


def test_scorer_falls_back_to_hosted_after_retry_fails() -> None:
    client = TestClient(
        create_app(
            ScorerSettings(hosted_llm_model="gemini-3.5-flash", hosted_llm_api_key="test-key"),
            primary_backend=AlwaysBrokenBackend(),
            fallback_backend=ValidFallbackBackend(),
        )
    )
    resp = client.post("/score", json=_sample_req().model_dump(mode="json"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["model"] == "gemini-3.5-flash"
    assert body["evidence_ids"] == ["card_1#c0"]
    metrics = client.get("/metrics").json()
    assert metrics["retries_total"] == 1
    assert metrics["fallbacks_total"] == 1


def test_scorer_abstains_without_evidence() -> None:
    client = TestClient(create_app(ScorerSettings()))
    resp = client.post("/score", json=_sample_req(with_evidence=False).model_dump(mode="json"))
    assert resp.status_code == 200
    assert resp.json()["abstained"] is True
    assert resp.json()["confidence"] == 0.0


def test_gemini_backend_requests_json_and_tracks_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "candidates": [{"content": {"parts": [{"text": '{"score": 3}'}]}}],
                "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 20},
            }

    def fake_post(url: str, **kwargs: Any) -> Response:
        captured["url"] = url
        captured.update(kwargs)
        return Response()

    monkeypatch.setattr("services.scorer.src.model.httpx.post", fake_post)
    backend = GeminiHostedBackend("private-test-key", "gemini-3.5-flash")
    assert backend.generate_score_json(_sample_req()) == '{"score": 3}'
    assert captured["headers"]["x-goog-api-key"] == "private-test-key"
    assert captured["json"]["generationConfig"]["responseMimeType"] == "application/json"
    assert backend.last_cost_usd == 0.000165
