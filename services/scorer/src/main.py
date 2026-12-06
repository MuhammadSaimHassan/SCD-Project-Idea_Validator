"""FastAPI entrypoint for M10 Scoring Model Server."""

from fastapi import FastAPI

from shared.schemas import DimensionScore, ScoreRequest

from .config import ScorerSettings
from .config import settings as default_settings
from .model import (
    FeatureRubricBackend,
    GeminiHostedBackend,
    HttpModelBackend,
    ScorerBackend,
    ScoringEngine,
    XAIHostedBackend,
)


def create_app(
    custom_settings: ScorerSettings | None = None,
    primary_backend: ScorerBackend | None = None,
    fallback_backend: ScorerBackend | None = None,
) -> FastAPI:
    cfg = custom_settings or default_settings
    app = FastAPI(title="M10 Scoring Model Server", version="0.1.0")

    hosted_primary = cfg.hosted_llm_as_primary and not cfg.model_backend_url
    provider = cfg.hosted_llm_provider.strip().casefold()
    hosted_backend: ScorerBackend | None
    if provider == "gemini":
        hosted_model_name = cfg.hosted_llm_model
        hosted_backend = (
            GeminiHostedBackend(
                cfg.hosted_llm_api_key,
                cfg.hosted_llm_model,
                cfg.request_timeout_seconds,
                cfg.hosted_input_cost_per_million,
                cfg.hosted_output_cost_per_million,
                cfg.hosted_llm_min_interval_seconds,
            )
            if cfg.hosted_llm_api_key
            else None
        )
        hosted_backend_name = "gemini-hosted"
        fallback_model_name = cfg.hosted_llm_model
    elif provider == "xai":
        hosted_model_name = cfg.xai_model
        hosted_backend = (
            XAIHostedBackend(
                cfg.xai_api_key,
                hosted_model_name,
                cfg.request_timeout_seconds,
                cfg.xai_input_cost_per_million,
                cfg.xai_output_cost_per_million,
                cfg.hosted_llm_min_interval_seconds,
            )
            if cfg.xai_api_key
            else None
        )
        hosted_backend_name = "xai-hosted"
        fallback_model_name = hosted_model_name
    else:
        raise ValueError("HOSTED_LLM_PROVIDER must be either 'gemini' or 'xai'")
    if hosted_primary and hosted_backend is None:
        required_key = "XAI_API_KEY" if provider == "xai" else "HOSTED_LLM_API_KEY"
        raise ValueError(f"{required_key} is required when hosted scoring is primary")
    primary: ScorerBackend = primary_backend or (
        HttpModelBackend(cfg.model_backend_url, cfg.primary_model_name, cfg.request_timeout_seconds)
        if cfg.model_backend_url
        else hosted_backend
        if hosted_primary and hosted_backend is not None
        else FeatureRubricBackend()
    )
    fallback: ScorerBackend = fallback_backend or (
        FeatureRubricBackend()
        if hosted_primary
        else hosted_backend
        if hosted_backend is not None
        else FeatureRubricBackend()
    )
    primary_name = hosted_model_name if hosted_primary else cfg.primary_model_name
    engine = ScoringEngine(
        primary,
        fallback,
        primary_model_name=primary_name,
        fallback_model_name=(
            "offline-feature-fallback"
            if hosted_primary or hosted_backend is None
            else fallback_model_name
        ),
    )

    app.state.settings = cfg
    app.state.engine = engine

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": cfg.service_name}

    @app.get("/ready")
    def ready() -> dict[str, str]:
        return {
            "status": "ready",
            "service": cfg.service_name,
            "model": primary_name,
            "primary_backend": (
                "hosted-local-model"
                if cfg.model_backend_url
                else hosted_backend_name
                if hosted_primary and hosted_backend is not None
                else "offline-features"
            ),
            "fallback_backend": (
                "offline-features"
                if hosted_primary
                else hosted_backend_name
                if hosted_backend is not None
                else "offline-features"
            ),
        }

    @app.get("/metrics")
    def metrics() -> dict[str, int | float | str]:
        eng: ScoringEngine = app.state.engine
        return {
            "service": cfg.service_name,
            "scores_total": eng.scores_total,
            "retries_total": eng.retries_total,
            "fallbacks_total": eng.fallbacks_total,
            "primary_cost_usd_total": eng.primary_cost_usd_total,
            "fallback_cost_usd_total": eng.fallback_cost_usd_total,
        }

    @app.post("/score", response_model=DimensionScore)
    def score(payload: ScoreRequest) -> DimensionScore:
        eng: ScoringEngine = app.state.engine
        return eng.score(payload)

    return app


app = create_app()
