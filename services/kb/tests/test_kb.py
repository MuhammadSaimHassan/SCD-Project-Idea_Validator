"""Unit and API tests for M6 Knowledge Base search, filters, and stats."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from services.kb.src.config import KBSettings
from services.kb.src.main import create_app

ROOT = Path(__file__).resolve().parents[3]


def test_kb_search_filters_and_stats() -> None:
    cfg = KBSettings(snapshot_path=ROOT / "eval" / "retrieval" / "eval_cards.jsonl")
    client = TestClient(create_app(cfg))

    assert client.get("/health").status_code == 200
    ready = client.get("/ready")
    assert ready.status_code == 200
    assert ready.json()["cards_indexed"] >= 150

    stats = client.get("/stats")
    assert stats.status_code == 200
    assert "counts_by_source" in stats.json()

    resp = client.post(
        "/search",
        json={
            "query": "HIPAA messaging doctors",
            "top_k": 5,
            "source_filter": ["yc"],
        },
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) >= 1
    assert all(item["source"] == "yc" for item in items)
    assert all("#c" in item["evidence_id"] for item in items)


def test_required_snapshot_fails_fast_when_missing(tmp_path: Path) -> None:
    cfg = KBSettings(snapshot_path=tmp_path / "missing.jsonl", require_snapshot=True)

    with pytest.raises(FileNotFoundError, match="Required KB snapshot is missing"):
        create_app(cfg)


def test_reload_reindexes_snapshot_and_requires_configured_token(tmp_path: Path) -> None:
    fixture_path = ROOT / "eval" / "retrieval" / "eval_cards.jsonl"
    cards = [json.loads(line) for line in fixture_path.read_text(encoding="utf-8").splitlines()]
    snapshot_path = tmp_path / "cards.jsonl"
    snapshot_path.write_text(json.dumps(cards[0]) + "\n", encoding="utf-8")
    cfg = KBSettings(
        snapshot_path=snapshot_path,
        require_snapshot=True,
        reload_token="test-reload-token",
    )
    client = TestClient(create_app(cfg))
    assert client.get("/ready").json()["cards_indexed"] == 1

    snapshot_path.write_text(
        "".join(json.dumps(card) + "\n" for card in cards[:2]),
        encoding="utf-8",
    )
    assert client.post("/reload").status_code == 403
    response = client.post("/reload", headers={"X-Reload-Token": "test-reload-token"})

    assert response.status_code == 200
    assert response.json()["cards_indexed"] == 2
    assert client.get("/ready").json()["cards_indexed"] == 2
