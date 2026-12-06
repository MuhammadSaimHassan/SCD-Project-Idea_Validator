"""Optional Qdrant persistence for the KB's dense retrieval vectors."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any, Protocol

import httpx


class VectorRecord(Protocol):
    evidence_id: str
    vector: list[float]


class QdrantVectorStore:
    """Small REST adapter for an isolated Qdrant collection."""

    def __init__(
        self,
        endpoint_url: str,
        *,
        collection_name: str = "idea_chunks",
        vector_size: int = 384,
        batch_size: int = 128,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._base_url = endpoint_url.rstrip("/")
        self.collection_name = collection_name
        self.vector_size = vector_size
        self.batch_size = batch_size
        self._client = http_client or httpx.Client(timeout=10.0)
        self._ensure_collection()

    def _collection_url(self) -> str:
        return f"{self._base_url}/collections/{self.collection_name}"

    def _ensure_collection(self) -> None:
        response = self._client.get(self._collection_url())
        if response.status_code == 404:
            created = self._client.put(
                self._collection_url(),
                json={"vectors": {"size": self.vector_size, "distance": "Cosine"}},
            )
            created.raise_for_status()
            return
        response.raise_for_status()
        result = response.json().get("result", {})
        vectors = result.get("config", {}).get("params", {}).get("vectors", {})
        if isinstance(vectors, dict) and vectors.get("size") != self.vector_size:
            raise ValueError(
                f"Qdrant collection {self.collection_name!r} uses vector size "
                f"{vectors.get('size')}, expected {self.vector_size}"
            )

    def sync(self, records: Sequence[VectorRecord]) -> None:
        """Idempotently upsert the current KB chunk vectors in bounded batches."""
        points_url = f"{self._collection_url()}/points?wait=true"
        for start in range(0, len(records), self.batch_size):
            batch = records[start : start + self.batch_size]
            points = [
                {
                    "id": str(uuid.uuid5(uuid.NAMESPACE_URL, record.evidence_id)),
                    "vector": record.vector,
                    "payload": {"evidence_id": record.evidence_id},
                }
                for record in batch
            ]
            response = self._client.put(points_url, json={"points": points})
            response.raise_for_status()

    def search(self, vector: list[float], limit: int) -> list[str]:
        """Return Qdrant evidence IDs ordered by cosine similarity."""
        response = self._client.post(
            f"{self._collection_url()}/points/search",
            json={"vector": vector, "limit": limit, "with_payload": ["evidence_id"]},
        )
        response.raise_for_status()
        matches = response.json().get("result", [])
        evidence_ids: list[str] = []
        for match in matches:
            payload: Any = match.get("payload")
            evidence_id = payload.get("evidence_id") if isinstance(payload, dict) else None
            if evidence_id:
                evidence_ids.append(str(evidence_id))
        return evidence_ids

    def ready(self) -> bool:
        """Check that the configured collection remains reachable."""
        response = self._client.get(self._collection_url())
        return response.is_success
