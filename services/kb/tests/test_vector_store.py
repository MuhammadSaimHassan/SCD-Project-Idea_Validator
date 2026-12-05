"""Tests for the optional Qdrant persistence and query adapter."""

from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from services.kb.src.vector_store import QdrantVectorStore


def test_qdrant_creates_syncs_searches_and_checks_collection() -> None:
    state: dict[str, Any] = {"exists": False, "points": []}

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/collections/idea_chunks"):
            if not state["exists"]:
                return httpx.Response(404, json={"status": "not found"})
            return httpx.Response(
                200,
                json={
                    "result": {
                        "config": {"params": {"vectors": {"size": 384, "distance": "Cosine"}}}
                    }
                },
            )
        if request.method == "PUT" and path.endswith("/collections/idea_chunks"):
            state["exists"] = True
            return httpx.Response(200, json={"result": True})
        if request.method == "PUT" and path.endswith("/points"):
            body = request.read()
            import json

            points = json.loads(body)["points"]
            state["points"] = list(state["points"]) + points
            return httpx.Response(200, json={"status": "ok"})
        if request.method == "POST" and path.endswith("/points/search"):
            points = list(state["points"])
            return httpx.Response(
                200,
                json={
                    "result": [
                        {"payload": point["payload"], "score": 1.0 - index / 10}
                        for index, point in enumerate(points[:10])
                    ]
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    store = QdrantVectorStore("http://qdrant:6333", http_client=client, batch_size=1)
    store.sync(
        [
            SimpleNamespace(evidence_id="card-a#c0", vector=[0.0] * 384),
            SimpleNamespace(evidence_id="card-b#c0", vector=[1.0] * 384),
        ]
    )

    assert store.search([0.0] * 384, 5) == ["card-a#c0", "card-b#c0"]
    assert store.ready() is True
    assert len(state["points"]) == 2


def test_qdrant_rejects_vector_size_mismatch() -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                json={
                    "result": {
                        "config": {"params": {"vectors": {"size": 128, "distance": "Cosine"}}}
                    }
                },
            )
        )
    )

    with pytest.raises(ValueError, match="expected 384"):
        QdrantVectorStore("http://qdrant:6333", http_client=client)


def test_qdrant_unavailable_fails_fast() -> None:
    client = httpx.Client(
        transport=httpx.MockTransport(lambda _request: httpx.Response(503))
    )

    with pytest.raises(httpx.HTTPStatusError):
        QdrantVectorStore("http://qdrant:6333", http_client=client)
