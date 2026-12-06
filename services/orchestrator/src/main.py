"""FastAPI entrypoint for M3 Discover and Validate orchestration."""

import httpx
from fastapi import FastAPI, HTTPException

from services.agentops.src.store import TraceStore
from services.critic.src.guardrails import InputRailViolation

from .config import OrchestratorSettings
from .config import settings as default_settings
from .schemas import (
    DiscoverWorkflowRequest,
    DiscoverWorkflowResponse,
    ValidateWorkflowRequest,
    ValidateWorkflowResponse,
)
from .state_machine import BudgetExceeded, Orchestrator


def create_app(custom_settings: OrchestratorSettings | None = None) -> FastAPI:
    cfg = custom_settings or default_settings
    app = FastAPI(title="M3 Discover and Validate Orchestrator", version="0.2.0")
    app.state.settings = cfg
    app.state.runs_total = 0

    def build_orchestrator() -> Orchestrator:
        return Orchestrator(
            config_dir=cfg.config_dir,
            snapshot_path=cfg.snapshot_path,
            max_steps=cfg.max_steps,
            max_cost_usd=cfg.max_cost_usd,
            max_debate_rounds=cfg.max_debate_rounds,
            trace_store=TraceStore(cfg.agentops_trace_dir),
            kb_url=cfg.kb_url,
            analyst_url=cfg.analyst_url,
            validators_url=cfg.validators_url,
            verdict_url=cfg.verdict_url,
            critic_url=cfg.critic_url,
            agentops_url=cfg.agentops_url,
            rubrics_dir=cfg.rubrics_dir,
            request_timeout_seconds=cfg.request_timeout_seconds,
        )

    app.state.build_orchestrator = build_orchestrator

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": cfg.service_name}

    @app.get("/ready")
    def ready() -> dict[str, str | int]:
        dependencies = {
            "kb": cfg.kb_url,
            "analyst": cfg.analyst_url,
            "validators": cfg.validators_url,
            "verdict": cfg.verdict_url,
            "critic": cfg.critic_url,
        }
        try:
            for name, base_url in dependencies.items():
                if base_url:
                    response = httpx.get(f"{base_url.rstrip('/')}/ready", timeout=1.5)
                    response.raise_for_status()
                elif name == "kb" and not cfg.snapshot_path.exists():
                    return {
                        "status": "degraded",
                        "service": cfg.service_name,
                        "reason": "knowledge snapshot is missing",
                    }
        except Exception:
            return {
                "status": "degraded",
                "service": cfg.service_name,
                "reason": "one or more workflow services are unavailable",
            }
        return {
            "status": "ready",
            "service": cfg.service_name,
            "max_steps": cfg.max_steps,
            "max_debate_rounds": cfg.max_debate_rounds,
        }

    @app.get("/metrics")
    def metrics() -> dict[str, str | int]:
        return {"service": cfg.service_name, "workflow_runs_total": app.state.runs_total}

    @app.post("/discover", response_model=DiscoverWorkflowResponse)
    def discover(payload: DiscoverWorkflowRequest) -> DiscoverWorkflowResponse:
        app.state.runs_total += 1
        orchestrator: Orchestrator = app.state.build_orchestrator()
        try:
            result = orchestrator.discover(
                payload.profile,
                max_ideas=payload.max_ideas,
                niche_wish=payload.niche_wish,
                run_id=payload.run_id,
                estimated_build_hours=payload.estimated_build_hours,
            )
        except BudgetExceeded as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except InputRailViolation as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            status_code = 422 if exc.response.status_code == 422 else 502
            raise HTTPException(
                status_code=status_code,
                detail="A downstream service rejected the Discover workflow request.",
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Discover workflow failed: {exc}") from exc
        return DiscoverWorkflowResponse.model_validate(result)

    @app.post("/validate", response_model=ValidateWorkflowResponse)
    def validate(payload: ValidateWorkflowRequest) -> ValidateWorkflowResponse:
        app.state.runs_total += 1
        orchestrator: Orchestrator = app.state.build_orchestrator()
        try:
            verdict = orchestrator.validate(
                payload.idea_text,
                payload.profile,
                idea_id=payload.idea_id,
                version=payload.version,
                estimated_build_hours=payload.estimated_build_hours,
                run_id=payload.run_id,
                simulate_thin_evidence=payload.simulate_thin_evidence,
            )
        except BudgetExceeded as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except InputRailViolation as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            status_code = 422 if exc.response.status_code == 422 else 502
            raise HTTPException(
                status_code=status_code,
                detail="A downstream service rejected the Validate workflow request.",
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Validate workflow failed: {exc}") from exc
        if orchestrator.gate_inputs is None:
            raise HTTPException(
                status_code=500, detail="Validate workflow did not produce gate inputs"
            )
        return ValidateWorkflowResponse(
            run_id=payload.run_id,
            verdict=verdict,
            evidence=orchestrator.run_evidence,
            gate_inputs=orchestrator.gate_inputs,
            events=orchestrator.events,
        )

    return app


app = create_app()
