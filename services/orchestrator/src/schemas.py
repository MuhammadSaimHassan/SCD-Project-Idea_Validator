"""M3 internal workflow request schemas."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import EvidenceItem, StudentProfile, Verdict
from shared.schemas.contracts import GateInputs


class DiscoverWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(..., min_length=1)
    profile: StudentProfile
    niche_wish: str = Field(default="", max_length=500)
    max_ideas: int = Field(default=3, ge=1, le=10)
    estimated_build_hours: float | None = Field(default=None, ge=0.0)


class ValidateWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(..., min_length=1)
    idea_id: str = Field(..., min_length=1)
    version: int = Field(default=1, ge=1)
    title: str = Field(..., min_length=2, max_length=200)
    idea_text: str = Field(..., min_length=5, max_length=5000)
    profile: StudentProfile
    estimated_build_hours: float = Field(..., ge=0.0)
    simulate_thin_evidence: bool = False


class DiscoverWorkflowResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    status: str
    ideas: list[dict[str, Any]]
    events: list[dict[str, Any]]


class ValidateWorkflowResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    verdict: Verdict
    evidence: list[EvidenceItem]
    gate_inputs: GateInputs
    events: list[dict[str, Any]]
