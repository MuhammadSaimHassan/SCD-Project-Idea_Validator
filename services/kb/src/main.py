"""FastAPI entrypoint for M6 Knowledge Base."""

import secrets

from fastapi import FastAPI, Header, HTTPException

from shared.schemas import SearchRequest, SearchResponse

from .config import KBSettings
from .config import settings as default_settings
from .retriever import HybridKnowledgeBase


def create_app(
    custom_settings: KBSettings | None = None,
    kb: HybridKnowledgeBase | None = None,
) -> FastAPI:
    cfg = custom_settings or default_settings
    app = FastAPI(title="M6 Knowledge Base", version="0.1.0")
    if cfg.require_snapshot and not cfg.snapshot_path.is_file():
        raise FileNotFoundError(f"Required KB snapshot is missing: {cfg.snapshot_path}")
    index = kb or HybridKnowledgeBase.from_snapshot(
        cfg.snapshot_path,
        vector_store_url=cfg.vector_store_url,
    )
    if cfg.require_snapshot and index.card_count == 0:
        raise ValueError(f"Required KB snapshot contains no cards: {cfg.snapshot_path}")

    app.state.settings = cfg
    app.state.kb = index
    app.state.searches_total = 0

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": cfg.service_name}

    @app.get("/ready")
    def ready() -> dict[str, str | int]:
        store: HybridKnowledgeBase = app.state.kb
        if store.vector_store is not None and not store.vector_store.ready():
            raise HTTPException(status_code=503, detail="Qdrant vector store is unavailable")
        return {
            "status": "ready",
            "service": cfg.service_name,
            "cards_indexed": store.card_count,
            "chunks_indexed": store.chunk_count,
            "vector_store": "qdrant" if store.vector_store is not None else "memory",
        }

    @app.get("/metrics")
    def metrics() -> dict[str, int | str]:
        store: HybridKnowledgeBase = app.state.kb
        return {
            "service": cfg.service_name,
            "searches_total": int(app.state.searches_total),
            "cards_indexed": store.card_count,
            "chunks_indexed": store.chunk_count,
        }

    @app.get("/stats")
    def stats() -> dict[str, object]:
        store: HybridKnowledgeBase = app.state.kb
        return store.stats()

    @app.post("/search", response_model=SearchResponse)
    def search(payload: SearchRequest) -> SearchResponse:
        app.state.searches_total += 1
        store: HybridKnowledgeBase = app.state.kb
        return store.search(payload, mode="hybrid")

    @app.post("/reload")
    def reload_snapshot(x_reload_token: str | None = Header(default=None)) -> dict[str, int | str]:
        if cfg.reload_token and not secrets.compare_digest(x_reload_token or "", cfg.reload_token):
            raise HTTPException(status_code=403, detail="Invalid KB reload token")
        store = HybridKnowledgeBase.from_snapshot(
            cfg.snapshot_path,
            vector_store_url=cfg.vector_store_url,
        )
        if cfg.require_snapshot and store.card_count == 0:
            raise ValueError(f"Required KB snapshot contains no cards: {cfg.snapshot_path}")
        app.state.kb = store
        return {
            "status": "reloaded",
            "cards_indexed": store.card_count,
            "chunks_indexed": store.chunk_count,
        }

    return app


app = create_app()
