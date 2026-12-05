"""Refresh verdict requests through the running M6, M9, and M10 services."""

import argparse
import json
import os
import time
from pathlib import Path

import httpx
from eval.verdict.harness import TuningCase, load_cases

from services.agentops.src.store import TraceStore
from services.orchestrator.src.state_machine import Orchestrator
from shared.schemas.contracts import GateInputs


def rebuild(
    source: Path,
    destination: Path,
    *,
    trace_dir: Path,
    config_dir: Path,
    snapshot: Path,
    kb_url: str,
    validators_url: str,
    scorer_url: str,
    expected_model: str,
    expected_backend: str,
) -> dict[str, int | str]:
    cases = load_cases(source)
    if trace_dir.exists() and any(trace_dir.glob("*.jsonl")):
        raise ValueError(f"Trace directory must be empty before a run: {trace_dir}")

    kb_ready = httpx.get(f"{kb_url.rstrip('/')}/ready", timeout=10).json()
    if kb_ready.get("status") != "ready" or int(kb_ready.get("cards_indexed", 0)) < 1500:
        raise RuntimeError(f"M6 is not ready with the full snapshot: {kb_ready}")
    validators_ready = httpx.get(f"{validators_url.rstrip('/')}/ready", timeout=10).json()
    scorer_ready = httpx.get(f"{scorer_url.rstrip('/')}/ready", timeout=10).json()
    if validators_ready.get("status") != "ready":
        raise RuntimeError(f"M9 is not ready: {validators_ready}")
    if (
        scorer_ready.get("status") != "ready"
        or scorer_ready.get("primary_backend") != expected_backend
        or scorer_ready.get("model") != expected_model
    ):
        raise RuntimeError(f"M10 is not using the requested hosted model: {scorer_ready}")

    orchestrator = Orchestrator(
        config_dir=config_dir,
        snapshot_path=snapshot,
        validators_url=validators_url,
        kb_url=kb_url,
        trace_store=TraceStore(trace_dir),
        request_timeout_seconds=180,
    )
    # Keep this benchmark focused on M6 retrieval plus M9/M10 scoring.
    orchestrator._trend_growth = lambda run_id, idea_text: 0.0

    refreshed: list[TuningCase] = []
    for index, case in enumerate(cases, start=1):
        run_id = case.request.run_id
        evidence = orchestrator._search(case.idea_text, run_id, top_k=20)
        estimated_hours = case.request.gate_inputs.estimated_build_hours
        scores = []
        for attempt in range(1, 5):
            try:
                scores = orchestrator._score(
                    run_id,
                    case.idea_text,
                    case.request.profile,
                    evidence,
                    estimated_hours,
                )
            except httpx.HTTPError as exc:
                if attempt == 4:
                    raise RuntimeError(
                        f"{case.case_id}: M9 scoring failed after four attempts: {exc}"
                    ) from exc
                delay = min(15 * (2 ** (attempt - 1)), 60)
                print(
                    f"M9 request failed for {case.case_id}; retrying in {delay}s: "
                    f"{type(exc).__name__}",
                    flush=True,
                )
                time.sleep(delay)
                continue
            if len(scores) == 6 and all(
                score.model == expected_model and not score.abstained and score.evidence_ids
                for score in scores
            ):
                break
            if attempt < 4:
                delay = min(15 * (2 ** (attempt - 1)), 60)
                print(f"Cooling down {delay}s before retrying {case.case_id}", flush=True)
                time.sleep(delay)
            print(
                f"Retrying {case.case_id}: hosted fallback or invalid score; "
                f"attempt {attempt}/4",
                flush=True,
            )
        if len(scores) != 6 or any(
            score.model != expected_model or score.abstained or not score.evidence_ids
            for score in scores
        ):
            models = sorted({score.model for score in scores})
            raise RuntimeError(
                f"{case.case_id}: expected six evidence-backed {expected_model} scores; "
                f"got {models}"
            )
        valid_evidence_ids = {item.evidence_id for item in evidence}
        if any(
            not set(score.evidence_ids).issubset(valid_evidence_ids) for score in scores
        ):
            raise RuntimeError(f"{case.case_id}: scorer cited an ID outside retrieved evidence")
        gate_inputs: GateInputs = orchestrator._gate_inputs(
            case.idea_text,
            case.request.profile,
            evidence,
            estimated_hours,
        )
        request = case.request.model_copy(
            update={"scores": scores, "gate_inputs": gate_inputs}
        )
        refreshed.append(case.model_copy(update={"request": request}))
        print(f"Scored {index}/{len(cases)}: {case.case_id}", flush=True)

    destination.parent.mkdir(parents=True, exist_ok=True)
    temp_path = destination.with_suffix(destination.suffix + ".tmp")
    temp_path.write_text(
        "".join(case.model_dump_json() + "\n" for case in refreshed), encoding="utf-8"
    )
    load_cases(temp_path)
    os.replace(temp_path, destination)
    return {
        "cases": len(refreshed),
        "cards_indexed": int(kb_ready["cards_indexed"]),
        "trace_records": len(orchestrator.trace_store.list_all()),
        "model": expected_model,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("eval/verdict/labeled_ideas.jsonl"))
    parser.add_argument(
        "--destination",
        type=Path,
        default=Path("eval/verdict/labeled_ideas_real_m9m10.jsonl"),
    )
    parser.add_argument(
        "--trace-dir", type=Path, default=Path("eval/verdict/traces/real-m9m10-v2")
    )
    parser.add_argument("--config-dir", type=Path, default=Path("config"))
    parser.add_argument("--snapshot", type=Path, default=Path("data/snapshot/cards.jsonl"))
    parser.add_argument("--kb-url", default="http://kb:8000")
    parser.add_argument("--validators-url", default="http://validators:8000")
    parser.add_argument("--scorer-url", default="http://scorer:8000")
    parser.add_argument("--model", default="gemini-3.5-flash")
    parser.add_argument("--backend", default="gemini-hosted")
    args = parser.parse_args()
    result = rebuild(
        args.source,
        args.destination,
        trace_dir=args.trace_dir,
        config_dir=args.config_dir,
        snapshot=args.snapshot,
        kb_url=args.kb_url,
        validators_url=args.validators_url,
        scorer_url=args.scorer_url,
        expected_model=args.model,
        expected_backend=args.backend,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
