"""M3 Discover and Validate workflows across the project's service modules."""

import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx

from services.agentops.src.budgets import (
    BudgetApprovalRequired,
    BudgetLimitExceeded,
    BudgetTracker,
)
from services.agentops.src.client import emit_trace
from services.agentops.src.store import TraceStore
from services.analyst.src.analyzer import GapItem, analyze_cards, load_cards
from services.critic.src.guardrails import check_claims
from services.ideator.src.agents import debate, gap_analyst, ideator
from services.kb.src.retriever import HybridKnowledgeBase
from services.validators.src.agents import (
    LocalScoreClient,
    ValidateScoresRequest,
    run_four_parallel_scorers,
)
from services.verdict.src.engine import evaluate_verdict
from shared.config import load_budgets, load_thresholds, load_weights_config
from shared.schemas import (
    CheckClaimResult,
    CheckRequest,
    ClaimItem,
    DimensionScore,
    EvidenceItem,
    IdeaCard,
    SearchRequest,
    SearchResponse,
    StudentProfile,
    TraceKind,
    TraceRecord,
    Verdict,
    VerdictRequest,
)
from shared.schemas.contracts import GateInputs


class BudgetExceeded(RuntimeError):
    """A run hit a hard per-run AgenticOps budget."""


_TOKEN_RE = re.compile(r"[a-z0-9]+")
_RISK_TERMS = {
    "healthcare": ("medical", "patient", "clinical", "diagnosis", "hipaa"),
    "legal": ("legal advice", "lawyer", "court filing", "divorce"),
    "financial": ("investment advice", "lending", "credit score", "bank account"),
    "sensitive data": ("biometric", "precise location", "health records", "ssn"),
}


class Orchestrator:
    """Run bounded workflows using M6, M7, M8, M9/M10, M11 and M12.

    Each service URL is optional so the same orchestrator can run in a local
    process for development. Container deployments set the URLs and use the
    independently deployed service APIs.
    """

    def __init__(
        self,
        config_dir: Path,
        snapshot_path: Path,
        max_steps: int = 40,
        max_cost_usd: float = 0.25,
        max_debate_rounds: int = 3,
        trace_store: TraceStore | None = None,
        *,
        kb_url: str = "",
        analyst_url: str = "",
        validators_url: str = "",
        verdict_url: str = "",
        critic_url: str = "",
        agentops_url: str = "",
        rubrics_dir: Path | None = None,
        request_timeout_seconds: float = 20.0,
    ) -> None:
        self.config_dir = config_dir
        self.snapshot_path = snapshot_path
        self.rubrics_dir = rubrics_dir or config_dir.parent / "rubrics"
        self.kb_url = kb_url.rstrip("/")
        self.analyst_url = analyst_url.rstrip("/")
        self.validators_url = validators_url.rstrip("/")
        self.verdict_url = verdict_url.rstrip("/")
        self.critic_url = critic_url.rstrip("/")
        self.agentops_url = agentops_url.rstrip("/")
        self.request_timeout_seconds = request_timeout_seconds
        self.max_steps = max_steps
        self.max_cost_usd = max_cost_usd
        self.max_debate_rounds = max_debate_rounds
        self.trace_store = trace_store or TraceStore(Path("data/traces"))
        raw_budgets = load_budgets(config_dir).get("per_run", {})
        self._budget_config = dict(raw_budgets)
        self._budget_config["max_steps"] = max_steps
        self._budget_config["max_cost_usd"] = max_cost_usd
        self.budgets = BudgetTracker(self._budget_config)
        self.traces: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self._run_evidence: dict[str, EvidenceItem] = {}
        self.gate_inputs: GateInputs | None = None
        self._local_kb: HybridKnowledgeBase | None = None
        self._local_cards: list[IdeaCard] | None = None
        self._local_scorer = LocalScoreClient()

    def _begin_run(self, run_id: str | None = None) -> str:
        self.budgets = BudgetTracker(self._budget_config)
        self.traces = []
        self.events = []
        self._run_evidence = {}
        self.gate_inputs = None
        return run_id or f"run_{uuid.uuid4().hex[:10]}"

    def _persist_trace(self, record: TraceRecord) -> None:
        self.traces.append(record.model_dump(mode="json"))
        if self.agentops_url:
            try:
                emit_trace(self.agentops_url, record)
                return
            except httpx.HTTPError:
                # Keep the run auditable if M13 is temporarily unavailable.
                pass
        self.trace_store.append(record)

    def _trace(
        self,
        run_id: str,
        agent: str,
        kind: TraceKind,
        tool: str,
        input_data: Any,
        output: Any,
        *,
        started: float,
        cost_usd: float = 0.0,
        pages_fetched: int = 0,
        error: str | None = None,
        model: str | None = None,
    ) -> None:
        step_id = self.budgets.usage.steps + 1
        try:
            self.budgets.consume(
                steps=1,
                pages_fetched=pages_fetched,
                cost_usd=cost_usd,
                approved=False,
            )
        except (BudgetLimitExceeded, BudgetApprovalRequired) as exc:
            record = TraceRecord(
                run_id=run_id,
                step_id=step_id,
                agent=agent,
                kind=TraceKind.DECISION,
                tool=tool,
                input=input_data,
                output=output,
                cost_usd=cost_usd,
                latency_ms=max(0, int((perf_counter() - started) * 1000)),
                model=model,
                error=str(exc),
                ts=datetime.now(UTC),
            )
            self._persist_trace(record)
            if isinstance(exc, BudgetApprovalRequired):
                raise
            raise BudgetExceeded(str(exc)) from exc

        record = TraceRecord(
            run_id=run_id,
            step_id=step_id,
            agent=agent,
            kind=kind,
            tool=tool,
            input=input_data,
            output=output,
            cost_usd=cost_usd,
            latency_ms=max(0, int((perf_counter() - started) * 1000)),
            model=model,
            error=error,
            ts=datetime.now(UTC),
        )
        self._persist_trace(record)
        self.events.append(
            {
                "step": step_id,
                "agent": agent,
                "tool": tool,
                "spend_usd": cost_usd,
                "message": self._event_message(agent, output, error),
                "ts": str(record.ts),
            }
        )

    @staticmethod
    def _event_message(agent: str, output: Any, error: str | None) -> str:
        if error:
            return f"{agent} failed: {error}"
        if isinstance(output, dict) and "message" in output:
            return str(output["message"])
        return f"{agent} completed {str(output)[:160]}"

    def _request(self, method: str, url: str, **kwargs: Any) -> Any:
        response = httpx.request(
            method,
            url,
            timeout=self.request_timeout_seconds,
            **kwargs,
        )
        response.raise_for_status()
        return response.json()

    def _cards(self) -> list[IdeaCard]:
        if self._local_cards is None:
            self._local_cards = load_cards(self.snapshot_path)
        return self._local_cards

    def _search(self, query: str, run_id: str, top_k: int = 20) -> list[EvidenceItem]:
        started = perf_counter()
        request = SearchRequest(query=query, top_k=top_k)
        if self.kb_url:
            data = self._request(
                "POST", f"{self.kb_url}/search", json=request.model_dump(mode="json")
            )
            response = SearchResponse.model_validate(data)
        else:
            if self._local_kb is None:
                self._local_kb = HybridKnowledgeBase(self._cards())
            response = self._local_kb.search(request)
        items = response.items
        self._run_evidence.update({item.evidence_id: item for item in items})
        self._trace(
            run_id,
            "knowledge_base",
            TraceKind.TOOL_CALL,
            "hybrid_search",
            request.model_dump(mode="json"),
            {"evidence_ids": [item.evidence_id for item in items], "items": len(items)},
            started=started,
        )
        return items

    def _gaps(self, run_id: str) -> list[GapItem]:
        started = perf_counter()
        if self.analyst_url:
            values = self._request("GET", f"{self.analyst_url}/gaps")
            gaps = [GapItem.model_validate(value) for value in values]
        else:
            _, gaps = analyze_cards(self._cards())
        self._trace(
            run_id,
            "niche_analyst",
            TraceKind.TOOL_CALL,
            "get_niche_gaps",
            {"source": "M7"},
            {"gaps": len(gaps), "niches": sorted({gap.niche for gap in gaps})},
            started=started,
        )
        return gaps

    def _trend_growth(self, run_id: str, idea_text: str) -> float:
        started = perf_counter()
        if self.analyst_url:
            cluster_values = self._request("GET", f"{self.analyst_url}/niches")
        else:
            clusters, _ = analyze_cards(self._cards())
            cluster_values = [cluster.model_dump(mode="json") for cluster in clusters]
        tokens = set(_TOKEN_RE.findall(idea_text.lower()))
        matching = []
        for cluster in cluster_values:
            name = str(cluster.get("name", ""))
            overlap = len(tokens.intersection(_TOKEN_RE.findall(name.lower())))
            matching.append((overlap, float(cluster.get("trend_slope", 0.0))))
        best_match = max(matching, default=(0, 0.0), key=lambda item: item[0])
        growth = best_match[1] if best_match[0] else 0.0
        self._trace(
            run_id,
            "niche_analyst",
            TraceKind.TOOL_CALL,
            "get_niche_trend",
            {"idea": idea_text[:200]},
            {"trend_growth": growth},
            started=started,
        )
        return growth

    def _score(
        self,
        run_id: str,
        idea_text: str,
        profile: StudentProfile,
        evidence: list[EvidenceItem],
        estimated_build_hours: float,
    ) -> list[DimensionScore]:
        idea_tokens = set(_TOKEN_RE.findall(idea_text.lower())) - {
            "a",
            "an",
            "and",
            "app",
            "assistant",
            "for",
            "from",
            "in",
            "of",
            "on",
            "platform",
            "service",
            "system",
            "the",
            "to",
            "tool",
            "with",
        }
        direct_competitor_count = sum(
            1
            for item in evidence
            if idea_tokens
            and len(idea_tokens.intersection(_TOKEN_RE.findall(item.quote.lower())))
            / len(idea_tokens)
            >= 0.45
        )
        request = ValidateScoresRequest(
            idea_text=idea_text,
            profile=profile,
            evidence=evidence,
            estimated_build_hours=estimated_build_hours,
            trend_growth=self._trend_growth(run_id, idea_text),
            direct_competitor_count=direct_competitor_count,
            gap_count=sum(
                1
                for item in evidence
                if any(
                    term in item.quote.lower()
                    for term in ("missing", "pain", "slow", "manual", "problem")
                )
            ),
        )
        started = perf_counter()
        if self.validators_url:
            values = self._request(
                "POST",
                f"{self.validators_url}/score-all",
                json=request.model_dump(mode="json"),
            )
            scores = [DimensionScore.model_validate(value) for value in values]
        else:
            scores = run_four_parallel_scorers(request, self._local_scorer, self.rubrics_dir)
        self._trace(
            run_id,
            "validation_scorers",
            TraceKind.TOOL_CALL,
            "score_all_dimensions",
            {"evidence_ids": [item.evidence_id for item in evidence]},
            {"scores": [score.model_dump(mode="json") for score in scores]},
            started=started,
            model="M9/M10",
        )
        return scores

    def _critic_check(
        self,
        run_id: str,
        claims: list[ClaimItem],
        evidence: list[EvidenceItem],
    ) -> list[CheckClaimResult]:
        request = CheckRequest(claims=claims, evidence=evidence, run_id=run_id)
        started = perf_counter()
        if self.critic_url:
            data = self._request(
                "POST", f"{self.critic_url}/check", json=request.model_dump(mode="json")
            )
            results = [CheckClaimResult.model_validate(row) for row in data.get("results", [])]
        else:
            results = check_claims(request).results
        self._trace(
            run_id,
            "critic",
            TraceKind.DECISION,
            "check_evidence_claims",
            request.model_dump(mode="json"),
            {"results": [row.model_dump(mode="json") for row in results]},
            started=started,
        )
        return results

    def _gate_inputs(
        self,
        idea_text: str,
        profile: StudentProfile,
        evidence: list[EvidenceItem],
        estimated_build_hours: float,
    ) -> GateInputs:
        unique_sources = {item.card_id for item in evidence}
        platforms = {item.source.lower() for item in evidence}
        lower_text = idea_text.lower()
        blockers = [
            label
            for label, terms in _RISK_TERMS.items()
            if any(term in lower_text for term in terms)
        ]
        idea_tokens = set(_TOKEN_RE.findall(idea_text.lower()))
        duplicate_name: str | None = None
        for item in evidence:
            evidence_tokens = set(_TOKEN_RE.findall(item.quote.lower()))
            relevant_tokens = idea_tokens - {"app", "tool", "platform", "system", "assistant"}
            union = relevant_tokens | evidence_tokens
            similarity = len(relevant_tokens & evidence_tokens) / max(1, len(union))
            if similarity >= 0.82:
                duplicate_name = item.quote[:100]
                break
        return GateInputs(
            n_sources=len(unique_sources),
            n_platforms=len(platforms),
            estimated_build_hours=estimated_build_hours,
            risk_blockers=blockers,
            duplicate_product_name=duplicate_name,
        )

    def _verdict(
        self,
        request: VerdictRequest,
    ) -> Verdict:
        started = perf_counter()
        weights_version, weights = load_weights_config(self.config_dir)
        thresholds = load_thresholds(self.config_dir)
        if self.verdict_url:
            data = self._request(
                "POST", f"{self.verdict_url}/verdict", json=request.model_dump(mode="json")
            )
            verdict = Verdict.model_validate(data)
        else:
            verdict = evaluate_verdict(
                request,
                weights_by_goal=weights,
                thresholds=thresholds,
                weights_version=weights_version,
                rubrics_version="orchestrated-rubrics@v1",
            )
        self._trace(
            request.run_id,
            "verdict_engine",
            TraceKind.DECISION,
            "evaluate_verdict",
            {
                "verdict_request": request.model_dump(mode="json"),
                "weights": {
                    goal.value: {dimension.value: value for dimension, value in values.items()}
                    for goal, values in weights.items()
                },
                "thresholds": thresholds,
                "weights_version": weights_version,
                "rubrics_version": "orchestrated-rubrics@v1",
            },
            verdict.model_dump(mode="json"),
            started=started,
        )
        return verdict

    def _validate_one(
        self,
        *,
        run_id: str,
        idea_id: str,
        version: int,
        idea_text: str,
        profile: StudentProfile,
        estimated_build_hours: float,
    ) -> tuple[Verdict, list[EvidenceItem]]:
        evidence = self._search(idea_text, run_id)
        scores = self._score(run_id, idea_text, profile, evidence, estimated_build_hours)

        # M12 checks each scoring explanation against the exact evidence IDs it cites.
        evidence_by_id = {item.evidence_id: item for item in evidence}
        claims: list[ClaimItem] = []
        grounded_scores: list[DimensionScore] = []
        for score in scores:
            cited = [evidence_by_id[eid] for eid in score.evidence_ids if eid in evidence_by_id]
            if not cited:
                grounded_scores.append(score)
                continue
            quote = cited[0].quote[:350]
            grounded_reason = (
                f"{score.dimension.value.replace('_', ' ').title()} is scored "
                f"{score.score:.1f}/5. {score.reason} Supporting source "
                f"({cited[0].source}): {quote}"
            )
            score = score.model_copy(update={"reason": grounded_reason})
            grounded_scores.append(score)
            claims.append(
                ClaimItem(
                    claim_id=score.dimension.value,
                    text=score.reason,
                    evidence_ids=[item.evidence_id for item in cited],
                )
            )
        scores = grounded_scores
        if claims:
            results = self._critic_check(run_id, claims, evidence)
            supported = {result.claim_id: result.supported for result in results}
            scores = [
                score.model_copy(
                    update={
                        "abstained": True,
                        "confidence": 0.0,
                        "evidence_ids": [],
                        "reason": (
                            "Critic could not verify the scorer explanation "
                            "against its cited evidence."
                        ),
                    }
                )
                if not supported.get(score.dimension.value, False)
                else score
                for score in scores
            ]

        request = VerdictRequest(
            idea_id=idea_id,
            version=version,
            run_id=run_id,
            profile=profile,
            scores=scores,
            gate_inputs=self._gate_inputs(idea_text, profile, evidence, estimated_build_hours),
        )
        self.gate_inputs = request.gate_inputs
        return self._verdict(request), evidence

    @property
    def run_evidence(self) -> list[EvidenceItem]:
        """Evidence collected during the active run, deduplicated by chunk ID."""
        return list(self._run_evidence.values())

    def discover(
        self,
        profile: StudentProfile,
        max_ideas: int = 5,
        niche_wish: str = "",
        run_id: str | None = None,
        estimated_build_hours: float | None = None,
    ) -> dict[str, Any]:
        run_id = self._begin_run(run_id)
        gaps = self._gaps(run_id)
        if niche_wish.strip():
            query_tokens = set(_TOKEN_RE.findall(niche_wish.lower()))
            matching = [
                gap
                for gap in gaps
                if query_tokens.intersection(
                    _TOKEN_RE.findall(f"{gap.niche} {gap.gap_summary}".lower())
                )
            ]
            wish_evidence = self._search(niche_wish, run_id, top_k=20)
            evidence_card_ids = {item.card_id for item in wish_evidence}
            evidence_gaps = [
                gap for gap in gaps if evidence_card_ids.intersection(gap.evidence_card_ids)
            ]
            gaps = matching or evidence_gaps

        started = perf_counter()
        candidates = ideator(gaps, profile.skills, profile.hours_per_week, limit=max_ideas)
        self._trace(
            run_id,
            "ideator",
            TraceKind.DECISION,
            "draft_ideas_from_gaps",
            {"niche_wish": niche_wish, "skills": profile.skills},
            {"ideas": [candidate.title for candidate in candidates]},
            started=started,
        )

        ranked: list[dict[str, Any]] = []
        existing_names = [card.name for card in self._cards()]
        for candidate in candidates:
            evidence = self._search(candidate.description, run_id, top_k=10)
            if not evidence:
                continue
            gap = next((item for item in gaps if item.niche == candidate.niche), None)
            claim_text = gap.gap_summary if gap else candidate.description
            grounded_ids = [item.evidence_id for item in evidence]
            critic_results = self._critic_check(
                run_id,
                [ClaimItem(claim_id="gap", text=claim_text, evidence_ids=grounded_ids)],
                evidence,
            )
            if not critic_results or not critic_results[0].supported:
                continue

            started = perf_counter()
            survivors, debate_trace = debate(
                [candidate],
                existing_names=existing_names,
                max_rounds=self.max_debate_rounds,
            )
            self._trace(
                run_id,
                "skeptic",
                TraceKind.DECISION,
                "debate_candidate",
                {"title": candidate.title, "round_limit": self.max_debate_rounds},
                debate_trace,
                started=started,
            )
            if not survivors:
                continue

            idea_text = (
                f"{candidate.description}\n\nGap analysis: {gap_analyst(gap)}"
                if gap
                else candidate.description
            )
            idea_id = f"idea_{uuid.uuid4().hex[:8]}"
            estimated = estimated_build_hours or min(
                profile.hours_per_week * profile.weeks_available * profile.team_size * 0.7,
                80.0,
            )
            verdict, scored_evidence = self._validate_one(
                run_id=run_id,
                idea_id=idea_id,
                version=1,
                idea_text=idea_text,
                profile=profile,
                estimated_build_hours=estimated,
            )
            ranked.append(
                {
                    "idea_id": idea_id,
                    "title": candidate.title,
                    "description": idea_text,
                    "evidence": [item.model_dump(mode="json") for item in scored_evidence],
                    "evidence_ids": list(
                        dict.fromkeys(
                            item.evidence_id
                            for item in scored_evidence
                            if item.card_id in candidate.gap_evidence_ids
                        )
                    )
                    or [item.evidence_id for item in scored_evidence],
                    "verdict": verdict.model_dump(mode="json"),
                }
            )

        ranked.sort(
            key=lambda row: (
                row["verdict"]["verdict"] == "GO",
                row["verdict"]["score"],
            ),
            reverse=True,
        )
        return {
            "run_id": run_id,
            "status": "completed",
            "ideas": ranked,
            "events": self.events,
        }

    def validate(
        self,
        idea_text: str,
        profile: StudentProfile,
        *,
        idea_id: str | None = None,
        version: int = 1,
        estimated_build_hours: float | None = None,
        run_id: str | None = None,
        simulate_thin_evidence: bool = False,
    ) -> Verdict:
        run_id = self._begin_run(run_id)
        available_hours = profile.hours_per_week * profile.weeks_available * profile.team_size
        estimate = estimated_build_hours or min(available_hours * 0.7, 80.0)
        if simulate_thin_evidence:
            started = perf_counter()
            self._trace(
                run_id,
                "knowledge_base",
                TraceKind.DECISION,
                "thin_evidence_mode",
                {"idea": idea_text[:160]},
                {"evidence_items": 0},
                started=started,
            )
            evidence: list[EvidenceItem] = []
            scores = run_four_parallel_scorers(
                ValidateScoresRequest(
                    idea_text=idea_text,
                    profile=profile,
                    evidence=evidence,
                    estimated_build_hours=estimate,
                ),
                self._local_scorer,
                self.rubrics_dir,
            )
            request = VerdictRequest(
                idea_id=idea_id or f"idea_{uuid.uuid4().hex[:8]}",
                version=version,
                run_id=run_id,
                profile=profile,
                scores=scores,
                gate_inputs=GateInputs(
                    n_sources=0,
                    n_platforms=0,
                    estimated_build_hours=estimate,
                ),
            )
            self.gate_inputs = request.gate_inputs
            return self._verdict(request)
        return self._validate_one(
            run_id=run_id,
            idea_id=idea_id or f"idea_{uuid.uuid4().hex[:8]}",
            version=version,
            idea_text=idea_text,
            profile=profile,
            estimated_build_hours=estimate,
        )[0]
